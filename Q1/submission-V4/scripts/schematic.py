#!/usr/bin/env python3
"""Evidence-linked editable SVG. Core is stdlib; optional real PDF/PNG export."""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET

NS = 'http://www.w3.org/2000/svg'
INK = 'http://www.inkscape.org/namespaces/inkscape'
ET.register_namespace('', NS)
TYPES = {'activation', 'inhibition', 'flow', 'association', 'temporal'}
SHAPES = {'box', 'ellipse', 'diamond', 'hexagon', 'parallelogram'}
ID = re.compile(r'^[A-Za-z_][A-Za-z0-9_.-]*$')
COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')
SENTINEL = '__TBD_FILL_ME__'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def normalized(text):
    return ' '.join(text.split())


def pdf_module():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        import fitz
        return fitz


def validate(model, root):
    errors, warnings, manifest = [], [], {'sources': [], 'elements': {}}
    def fail(s): errors.append(s)
    if model.get('version') != 1:
        fail('unsupported model version')
    if not model.get('title') or not model.get('nodes'):
        fail('title and nonempty nodes are required')
    root = Path(root).resolve()
    registry, texts = {}, {}
    for source in model.get('sources', []):
        sid = source.get('id')
        if not isinstance(sid, str) or sid in registry:
            fail('invalid/duplicate source ID'); continue
        registry[sid] = source
        try:
            path = (root / source['path']).resolve()
            if not path.is_relative_to(root):
                raise ValueError('source escapes root')
            raw = path.read_bytes()
            sha = digest(raw)
            if source.get('sha256') and source['sha256'] != sha:
                fail(f'{sid}: source hash changed')
            entry = dict(source, sha256=sha, bytes=len(raw))
            if path.suffix.lower() == '.pdf':
                with pdf_module().open(path) as doc:
                    texts[sid] = [p.get_text() for p in doc]
                entry['pages'] = len(texts[sid])
            else:
                try:
                    texts[sid] = [raw.decode('utf-8-sig')]
                except UnicodeDecodeError:
                    texts[sid] = []
            manifest['sources'].append(entry)
        except Exception as exc:
            fail(f'{sid}: source read failed: {exc}')
    all_ids = set()
    nodes = {n.get('id'): n for n in model.get('nodes', [])}
    groups = {g.get('id'): g for g in model.get('groups', [])}
    for collection in ('nodes', 'edges', 'groups'):
        for item in model.get(collection, []):
            eid = item.get('id', '')
            if not isinstance(eid, str) or not ID.fullmatch(eid) or eid in all_ids:
                fail(f'invalid/duplicate element ID: {eid}')
            all_ids.add(eid)
            evidence = item.get('evidence', [])
            if not evidence:
                fail(f'{eid}: missing evidence')
            checks = []
            for ev in evidence:
                sid = ev.get('source')
                rec = dict(ev, check='failed')
                if sid not in texts or not ev.get('locator'):
                    fail(f'{eid}: missing source or locator')
                else:
                    pages = texts[sid]
                    is_pdf = str(registry[sid]['path']).lower().endswith('.pdf')
                    page = ev.get('page')
                    page_ok = isinstance(page, int) and not isinstance(page, bool) and 1 <= page <= len(pages)
                    if is_pdf and not page_ok:
                        fail(f'{eid}: PDF evidence needs a valid 1-based page')
                    elif ev.get('kind') == 'visual':
                        if not ev.get('observation') or ev.get('reviewed') is not True:
                            fail(f'{eid}: visual evidence requires an observed description and review')
                        else:
                            rec['check'] = 'review_assertion_only'
                            warnings.append(f'{eid}: visual evidence requires independent inspection')
                    else:
                        content = pages[page - 1] if is_pdf else '\n'.join(pages)
                        quote = ev.get('quote', '')
                        if not quote or normalized(quote) not in normalized(content):
                            fail(f'{eid}: quote not found at source/page')
                        else:
                            rec['check'] = 'quote_present_not_semantics_verified'
                checks.append(rec)
            manifest['elements'][eid] = {'collection': collection, 'evidence': checks}
            if collection == 'edges':
                via = item.get('via', [])
                if not isinstance(via, list) or any(not isinstance(p, (list, tuple)) or len(p) != 2 or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in p) for p in via):
                    fail(f'{eid}: via must contain finite [x,y] points')
                if item.get('source') not in nodes or item.get('target') not in nodes:
                    fail(f'{eid}: dangling edge endpoint')
                if item.get('type') not in TYPES:
                    fail(f'{eid}: unknown relation type')
                if item.get('status', 'reported') not in ('reported', 'uncertain'):
                    fail(f'{eid}: invalid relation status')
                if item.get('status') == 'uncertain' and not item.get('uncertainty'):
                    fail(f'{eid}: uncertain relation needs explanation')
                if item.get('source') == item.get('target') and not item.get('via'):
                    fail(f'{eid}: self-loop needs explicit via routing')
            else:
                if not isinstance(item.get('label'), str) or not item['label'].strip():
                    fail(f'{eid}: missing label')
            if collection == 'nodes':
                if item.get('group') and item['group'] not in groups:
                    fail(f'{eid}: missing group')
                if item.get('category') and item['category'] not in model.get('categories', {}):
                    fail(f'{eid}: category missing from mapping')
                if item.get('shape') and item['shape'] not in SHAPES:
                    fail(f'{eid}: unknown shape; use one of ' + ', '.join(sorted(SHAPES)))
                if ('value' in item) != ('unit' in item):
                    fail(f'{eid}: value and unit must be supplied together')
                for key in ('x', 'y', 'w', 'h'):
                    if key in item and (not isinstance(item[key], (int, float)) or not math.isfinite(item[key])):
                        fail(f'{eid}: invalid geometry {key}')
                if ('x' in item) != ('y' in item):
                    fail(f'{eid}: provide both x and y')
                if item.get('w', 1) <= 0 or item.get('h', 1) <= 0:
                    fail(f'{eid}: nonpositive box')
    for gid, group in groups.items():
        seen, current = set(), gid
        while current:
            if current in seen:
                fail(f'{gid}: containment cycle'); break
            seen.add(current)
            if current not in groups:
                fail(f'{gid}: unknown parent group'); break
            current = groups[current].get('parent')
        if not any(n.get('group') == gid for n in nodes.values()) and not any(g.get('parent') == gid for g in groups.values()):
            fail(f'{gid}: empty group')
    for category, value in model.get('categories', {}).items():
        color = value.get('color') if isinstance(value, dict) else value
        if not isinstance(color, str) or not COLOR.fullmatch(color):
            fail(f'{category}: invalid color')
    panels_raw = model.get('panels', [])
    if not isinstance(panels_raw, list):
        fail('panels must be a list')
        panels_raw = []
    panel_ids = []
    for panel in panels_raw:
        pid = panel.get('id') if isinstance(panel, dict) else None
        if not isinstance(pid, str) or not pid.strip():
            fail('invalid panel definition: missing id'); continue
        if not ID.fullmatch(pid):
            fail(f'panel id must match element ID pattern: {pid}')
        if pid in panel_ids:
            fail(f'duplicate panel id: {pid}')
        panel_ids.append(pid)
    used_panels = set()
    for n in nodes.values():
        if n.get('panel'):
            used_panels.add(n['panel'])
            if panel_ids and n['panel'] not in panel_ids:
                fail(f'{n["id"]}: panel {n["panel"]!r} not defined in panels')
    if used_panels:
        for n in nodes.values():
            if not n.get('panel'):
                fail(f'{n.get("id")}: node missing panel while panels are in use (assign every node to a panel)')
    for pid in panel_ids:
        if pid not in used_panels:
            warnings.append(f'panel {pid}: no nodes assigned')
    canvas = model.get('canvas', {})
    for k in ('width_mm', 'height_mm', 'dpi', 'font_size', 'stroke_width', 'min_font_size'):
        if k in canvas and (not isinstance(canvas[k], (float, int)) or not math.isfinite(canvas[k]) or canvas[k] <= 0):
            fail(f'canvas {k} must be positive and finite')
    if canvas.get('dpi', 300) > 2400:
        fail('DPI exceeds 2400; choose a bounded export resolution')
    return errors, warnings, manifest


def text_width(s, size):
    return sum(1.0 if unicodedata.east_asian_width(c) in ('F', 'W') else 0.57 for c in s) * size


def wrapped(s, width, size):
    lines = []
    for paragraph in str(s).split('\n'):
        line = ''
        for token in re.findall(r'\S+\s*|\s+', paragraph):
            if text_width(line + token, size) <= width:
                line += token
            else:
                if line: lines.append(line.rstrip())
                line = ''
                for char in token:
                    if text_width(line + char, size) > width and line:
                        lines.append(line.rstrip()); line = ''
                    line += char
        lines.append(line.rstrip())
    return lines or ['']


def child(parent, tag, **attrs):
    return ET.SubElement(parent, '{' + NS + '}' + tag, {k.replace('_', '-'): str(v) for k, v in attrs.items()})


def _text_color_for_fill(hex_color):
    if isinstance(hex_color, str) and COLOR.fullmatch(hex_color):
        r = int(hex_color[1:3], 16)
        g = int(hex_color[3:5], 16)
        b = int(hex_color[5:7], 16)
        if 0.299 * r + 0.587 * g + 0.114 * b < 140:
            return '#FFFFFF'
    return '#172536'


def label(parent, text, x, y, size, anchor='middle', fill='#172536', **attrs):
    node = child(parent, 'text', x=x, y=y, font_size=size, text_anchor=anchor, fill=fill, **attrs)
    node.text = str(text)
    return node


def clip(box, toward):
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    scale = min((w / 2) / abs(dx) if dx else float('inf'), (h / 2) / abs(dy) if dy else float('inf'))
    return (cx + dx * scale, cy + dy * scale) if math.isfinite(scale) else (cx, cy)


def overlaps(a, b):
    return min(a[0]+a[2], b[0]+b[2]) > max(a[0], b[0]) and min(a[1]+a[3], b[1]+b[3]) > max(a[1], b[1])


def segment_hits(a, b, box):
    # Liang-Barsky against the interior of an unrelated node.
    x, y, w, h = box; dx, dy = b[0]-a[0], b[1]-a[1]
    lo, hi = 0., 1.
    for p, q in ((-dx, a[0]-x), (dx, x+w-a[0]), (-dy, a[1]-y), (dy, y+h-a[1])):
        if abs(p) < 1e-9:
            if q < 0: return False
        elif p < 0: lo = max(lo, q/p)
        else: hi = min(hi, q/p)
    return lo < hi and hi > 0 and lo < 1


def auto_layout(nodes, edges, x_off, y_off, avail_width, fs):
    """Left-to-right DAG layout for one node subset. Explicit x/y stay canvas-absolute."""
    warnings = []
    subset = {n['id'] for n in nodes}
    ranks = {n['id']: 0 for n in nodes}
    indegree = {n['id']: 0 for n in nodes}
    adjacency = {n['id']: [] for n in nodes}
    for edge in edges:
        if edge['type'] != 'association' and edge['source'] in subset and edge['target'] in subset:
            adjacency[edge['source']].append(edge['target'])
            indegree[edge['target']] += 1
    queue = [key for key, deg in indegree.items() if deg == 0]
    done = []
    while queue:
        key = queue.pop(0); done.append(key)
        for target in adjacency[key]:
            ranks[target] = max(ranks[target], ranks[key] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if len(done) != len(nodes):
        warnings.append('cycle: grid fallback, visually review and route feedback edges')
        ranks = {n['id']: i % 3 for i, n in enumerate(nodes)}
    cols = max(ranks.values()) + 1 if ranks else 1
    if cols > 4 and any('x' not in n for n in nodes):
        warnings.append('many ranks: consider manual layout or multiple panels')
    col_width = (avail_width - 64) / max(cols, 1)
    counts = {}; boxes = {}; lines = {}
    for n in nodes:
        rank = ranks[n['id']]; row = counts.get(rank, 0); counts[rank] = row + 1
        w = n.get('w', max(48, min(122, col_width - 28)))
        txt = n['label'] + ('\n' + str(n['value']) + ' ' + str(n['unit']) if 'value' in n else '')
        lines[n['id']] = wrapped(txt, w - 16, fs)
        h = n.get('h', max(48, len(lines[n['id']]) * fs * 1.3 + 20))
        boxes[n['id']] = (n.get('x', x_off + 32 + rank * col_width), n.get('y', y_off + row * 100), w, h)
        if len(lines[n['id']]) * fs * 1.3 > h - 12:
            warnings.append(n['id'] + ': label overflow')
    return boxes, lines, warnings


def render(model):
    warnings = []
    canvas = model.get('canvas', {})
    width = canvas.get('width_mm', 180) * 72 / 25.4
    fs, stroke = canvas.get('font_size', 9), canvas.get('stroke_width', 1.2)
    if fs < canvas.get('min_font_size', 7): warnings.append('font smaller than requested minimum')
    note = model.get('note', canvas.get('note', ''))
    single_panel_letter = model.get('panel', canvas.get('panel', ''))
    nodes = model['nodes']
    edges = model.get('edges', [])
    boxes, lines = {}, {}

    # ---- layout ----
    panel_defs, panel_labels, panel_origin = {}, {}, {}
    node_panel = {n['id']: n.get('panel') for n in nodes if n.get('panel')}
    if node_panel:
        defined = model.get('panels') or []
        if defined:
            order = [p['id'] for p in defined]
            label_map = {p['id']: p.get('label', p['id']) for p in defined}
        else:
            order = list(dict.fromkeys(node_panel.values()))
            label_map = {p: p for p in order}
        # Defensive: keep a node with a missing/unknown panel in the last funded cell.
        last = order[-1] if order else None
        cells = {pid: [] for pid in order}
        for n in nodes:
            p = n.get('panel') if n.get('panel') in cells else last
            cells[p].append(n)
        ncols = 1 if len(order) <= 1 else 2
        gutter = 32
        cell_w = (width - 48 - (ncols - 1) * gutter) / ncols
        local = {}
        for i, pid in enumerate(order):
            col, row = i % ncols, i // ncols
            x_off = 24 + col * (cell_w + gutter)
            pb, pl, pw = auto_layout(cells[pid], edges, 0, 112, cell_w, fs)
            warnings += pw
            local[pid] = (pb, pl, x_off, row)
        row_bottoms = {}
        for pid, (pb, _, _, row) in local.items():
            bottom = max((b[1] + b[3]) for b in pb.values()) if pb else 112 + 48
            row_bottoms.setdefault(row, []).append(bottom)
        row_dy = {}
        dy = 0
        for row in sorted(row_bottoms):
            row_dy[row] = dy
            dy += (max(row_bottoms[row]) - 58) + 12 + 32
        for pid, (pb, pl, x_off, row) in local.items():
            shift = row_dy[row]
            for nid, (x, y, w, h) in pb.items():
                boxes[nid] = (x + x_off, y + shift, w, h)
            lines.update(pl)
            panel_origin[pid] = shift
    else:
        b2, l2, w2 = auto_layout(nodes, edges, 0, 90, width, fs)
        warnings += w2; boxes.update(b2); lines.update(l2)

    groups = {g['id']: g for g in model.get('groups', [])}; gboxes = {}
    def group_box(gid):
        if gid in gboxes: return gboxes[gid]
        children = [boxes[n['id']] for n in nodes if n.get('group') == gid]
        children += [group_box(k) for k, v in groups.items() if v.get('parent') == gid]
        left = min(b[0] for b in children)-12; top = min(b[1] for b in children)-28
        right = max(b[0]+b[2] for b in children)+12; bottom = max(b[1]+b[3] for b in children)+12
        gboxes[gid] = (left, top, right-left, bottom-top)
        return gboxes[gid]
    for gid in groups: group_box(gid)

    if node_panel:
        group_nodes = {}
        for n in nodes:
            cur = n.get('group')
            while cur and cur in groups:
                group_nodes.setdefault(cur, set()).add(n['id'])
                cur = groups[cur].get('parent')
        for pid in order:
            member = {n['id'] for n in cells[pid]}
            content = [boxes[nid] for nid in member]
            for gid, mids in group_nodes.items():
                if mids and mids <= member:
                    content.append(gboxes[gid])
                elif mids and (mids & member):
                    warnings.append(f'group {gid}: spans multiple panels; adjust membership or boundaries')
            if content:
                left = min(b[0] for b in content)-12
                right = max(b[0]+b[2] for b in content)+12
                top = panel_origin[pid] + 58
                bottom = max(b[1]+b[3] for b in content)+12
            else:
                _, _, x_off, _ = local[pid]
                left = x_off
                right = x_off + cell_w
                top = panel_origin[pid] + 58
                bottom = top + 100
            panel_defs[pid] = (left, top, right-left, bottom-top)
            panel_labels[pid] = label_map.get(pid, pid)
        for gid, box in gboxes.items():
            for pid, pbox in panel_defs.items():
                if box is not None and overlaps(box, pbox) and not (group_nodes.get(gid, set()) and group_nodes[gid] <= {n['id'] for n in cells[pid]}):
                    warnings.append(f'group {gid}: overlaps panel {pid} compartment')

    used_categories = list(dict.fromkeys(n['category'] for n in nodes if n.get('category')))
    used_types = list(dict.fromkeys(e['type'] for e in edges))
    all_regions = {**boxes, **gboxes, **panel_defs}
    legend_y = max(b[1]+b[3] for b in all_regions.values())+30
    legend_lines = len(used_categories)+len(used_types)+int(any(e.get('status') == 'uncertain' for e in edges))
    note_lines = wrapped(note, width-50, fs-1) if note else []
    natural_height = legend_y+legend_lines*18+len(note_lines)*14+28
    height = canvas.get('height_mm', natural_height*25.4/72)*72/25.4
    if height < natural_height: warnings.append('canvas height clips content/legend; increase height or edit layout')
    for key, box in all_regions.items():
        if box[0] < 0 or box[1] < 45 or box[0]+box[2] > width or box[1]+box[3] > height:
            warnings.append(key+': outside content canvas')
    ids = list(boxes)
    for i, key in enumerate(ids):
        for other in ids[i+1:]:
            if overlaps(boxes[key], boxes[other]): warnings.append(f'node overlap: {key}, {other}')
    gids = list(groups)
    for i, key in enumerate(gids):
        for other in gids[i+1:]:
            if groups[key].get('parent') == groups[other].get('parent') and overlaps(gboxes[key], gboxes[other]):
                warnings.append(f'sibling group overlap: {key}, {other}')
    for n in nodes:
        ancestors = set(); current = n.get('group')
        while current and current in groups: ancestors.add(current); current = groups[current].get('parent')
        for gid, box in gboxes.items():
            if gid not in ancestors and overlaps(boxes[n['id']], box): warnings.append(f'{n["id"]}: overlaps unrelated group {gid}')
    root = ET.Element('{'+NS+'}svg', {'width':f'{width*25.4/72:.6f}mm', 'height':f'{height*25.4/72:.6f}mm', 'viewBox':f'0 0 {width} {height}', 'font-family':canvas.get('font', 'sans-serif')})
    child(root, 'title').text = model['title']
    child(root, 'desc').text = 'Source-linked editable scientific schematic; see provenance.json. Geometry checks do not prove scientific meaning.'
    child(root, 'rect', width=width, height=height, fill='white')
    layers = {name: child(root, 'g', id='layer-'+name) for name in ('panels', 'groups', 'edges', 'nodes', 'labels', 'legend')}
    for name, layer in layers.items():
        layer.set('{'+INK+'}groupmode', 'layer'); layer.set('{'+INK+'}label', name)
    title = (single_panel_letter + '  ' + model['title']).strip() if not panel_defs else model['title']
    for i, line in enumerate(wrapped(title, width-48, fs+3)):
        label(layers['labels'], line, 24, 28+i*(fs+5), fs+3, 'start', font_weight='bold')
        if 28+i*(fs+5) > 60: warnings.append('title intrudes into figure area')
    # Panel boxes are background compartments; letters label each subfigure.
    for pid, box in panel_defs.items():
        x, y, w, h = box
        g = child(layers['panels'], 'g', id='panel-'+pid)
        child(g, 'rect', x=x, y=y, width=w, height=h, rx=10, fill='none', stroke='#9AA7B5', stroke_width=0.6, stroke_dasharray='3 3')
        label(g, panel_labels.get(pid, pid), x+8, y+18, fs+1, 'start', font_weight='bold')
    # Parent boxes precede children so nested compartments remain visible.
    def depth(gid):
        return 1+depth(groups[gid]['parent']) if groups[gid].get('parent') else 0
    for gid in sorted(groups, key=depth):
        x,y,w,h = gboxes[gid]
        g = child(layers['groups'], 'g', id=gid, data_evidence=json.dumps(groups[gid]['evidence'], ensure_ascii=False))
        child(g, 'rect', x=x,y=y,width=w,height=h,rx=8,fill='#F7F9FC',stroke='#98A9BA',stroke_width=0.8)
        label(g, groups[gid]['label'], x+9,y+16,fs-1,'start')
        if text_width(groups[gid]['label'], fs-1) > w-18: warnings.append(gid+': group label overflow')
    def line_mark(parent, points, typ, uncertain=False):
        dash = None
        if typ == 'temporal': dash = '6 3'
        if uncertain: dash = '4 3'
        attrs = {'fill':'none','stroke':'#334C61','stroke_width':stroke,'stroke_linejoin':'round'}
        if dash: attrs['stroke_dasharray'] = dash
        child(parent,'polyline',points=' '.join(f'{x:.3f},{y:.3f}' for x,y in points),**attrs)
        x,y = points[-1]; px,py = points[-2]; angle=math.atan2(y-py,x-px)
        ux,uy=math.cos(angle),math.sin(angle); vx,vy=-uy,ux
        if typ == 'inhibition':
            child(parent,'line',x1=x+vx*5,y1=y+vy*5,x2=x-vx*5,y2=y-vy*5,stroke='#334C61',stroke_width=stroke+0.5)
        elif typ == 'activation':
            p=[(x,y),(x-ux*7+vx*3.3,y-uy*7+vy*3.3),(x-ux*7-vx*3.3,y-uy*7-vy*3.3)]
            child(parent,'polygon',points=' '.join(f'{a},{b}' for a,b in p),fill='#334C61')
        elif typ in ('flow', 'temporal'):
            p=[(x,y),(x-ux*7+vx*3.3,y-uy*7+vy*3.3),(x-ux*7-vx*3.3,y-uy*7-vy*3.3)]
            child(parent,'polygon',points=' '.join(f'{a},{b}' for a,b in p),fill='white',stroke='#334C61',stroke_width=0.7)
        # association: no arrowhead, line only.
    para = {}
    for edge in edges:
        para.setdefault(frozenset((edge['source'], edge['target'])), []).append(edge['id'])
    offsets = {}
    for key, ids in para.items():
        if len(ids) > 1:
            warnings.append('parallel/bidirectional edges between ' + ' and '.join(sorted(key)) + ': offsets applied if straight, otherwise review routing')
            for i, eid in enumerate(ids):
                offsets[eid] = (i - (len(ids) - 1) / 2) * 5
        else:
            offsets[ids[0]] = 0
    for edge in edges:
        a,b=boxes[edge['source']],boxes[edge['target']]
        ac=(a[0]+a[2]/2,a[1]+a[3]/2); bc=(b[0]+b[2]/2,b[1]+b[3]/2)
        via=edge.get('via', [])
        points=[clip(a, via[0] if via else bc)]+via+[clip(b, via[-1] if via else ac)]
        # A small terminal gap keeps a T-bar separate from the target border.
        end, prior = points[-1], points[-2]
        distance = math.dist(end, prior)
        if distance > 12:
            gap = 5 if edge['type'] == 'inhibition' else 2
            points[-1] = (end[0] + (prior[0]-end[0])*gap/distance, end[1] + (prior[1]-end[1])*gap/distance)
        off = offsets.get(edge['id'], 0)
        if off and not via:
            # Use canonical endpoint order so bidirectional edges separate to opposite sides.
            if edge['source'] <= edge['target']:
                c1, c2 = ac, bc
            else:
                c1, c2 = bc, ac
            dx, dy = c2[0]-c1[0], c2[1]-c1[1]; ln = math.hypot(dx, dy) or 1
            opx, opy = -dy/ln, dx/ln
            points = [(x+opx*off, y+opy*off) for x,y in points]
        g=child(layers['edges'],'g',id=edge['id'],data_relation=edge['type'],data_source=edge['source'],data_target=edge['target'],data_evidence=json.dumps(edge['evidence'],ensure_ascii=False))
        line_mark(g,points,edge['type'],edge.get('status')=='uncertain')
        for key, box in boxes.items():
            if key not in (edge['source'],edge['target']) and any(segment_hits(p,q,box) for p,q in zip(points,points[1:])):
                warnings.append(edge['id']+': crosses unrelated node '+key)
        if edge.get('label'):
            p,q=points[len(points)//2-1:len(points)//2+1]
            tx,ty=(p[0]+q[0])/2,(p[1]+q[1])/2-6
            label(layers['labels'],edge['label'],tx,ty,fs-1)
            if text_width(edge['label'],fs-1)>math.dist(p,q): warnings.append(edge['id']+': edge label needs visual routing check')
    for n in nodes:
        x,y,w,h=boxes[n['id']]; cat=model.get('categories',{}).get(n.get('category'),'#E8EEF4')
        fill=cat['color'] if isinstance(cat,dict) else cat
        g=child(layers['nodes'],'g',id=n['id'],data_evidence=json.dumps(n['evidence'],ensure_ascii=False))
        shape = n.get('shape', 'box')
        shape_attrs = {'fill':fill,'stroke':'#536A80','stroke_width':stroke}
        if shape == 'ellipse':
            child(g,'ellipse',cx=x+w/2,cy=y+h/2,rx=w/2,ry=h/2,**shape_attrs)
        elif shape == 'diamond':
            child(g,'polygon',points=f'{x+w/2},{y} {x+w},{y+h/2} {x+w/2},{y+h} {x},{y+h/2}',**shape_attrs)
        elif shape == 'hexagon':
            d=8
            child(g,'polygon',points=f'{x+d},{y} {x+w-d},{y} {x+w},{y+h/2} {x+w-d},{y+h} {x+d},{y+h} {x},{y+h/2}',**shape_attrs)
        elif shape == 'parallelogram':
            d=10
            child(g,'polygon',points=f'{x+d},{y} {x+w},{y} {x+w-d},{y+h} {x},{y+h}',**shape_attrs)
        else:
            child(g,'rect',x=x,y=y,width=w,height=h,rx=6,**shape_attrs)
        txt_fill = _text_color_for_fill(fill)
        for i,line in enumerate(lines[n['id']]):
            label(g,line,x+w/2,y+h/2+(i-(len(lines[n['id']])-1)/2)*fs*1.3+fs*.35,fs,fill=txt_fill)
    yy=legend_y
    for category in used_categories:
        val=model['categories'][category]; col=val['color'] if isinstance(val,dict) else val
        txt=val.get('label',category) if isinstance(val,dict) else category
        child(layers['legend'],'rect',x=24,y=yy-9,width=12,height=10,fill=col,stroke='#536A80',stroke_width=.7)
        label(layers['legend'],txt,44,yy,fs-1,'start'); yy+=18
    for typ in used_types:
        line_mark(layers['legend'],[(24,yy-3),(50,yy-3)],typ)
        label(layers['legend'],typ,60,yy,fs-1,'start'); yy+=18
    if any(e.get('status')=='uncertain' for e in edges):
        child(layers['legend'],'line',x1=24,y1=yy-3,x2=50,y2=yy-3,stroke='#334C61',stroke_dasharray='4 3')
        label(layers['legend'],'uncertain relationship',60,yy,fs-1,'start'); yy+=18
    for line in note_lines:
        label(layers['legend'],line,24,yy+8,fs-1,'start'); yy+=14
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), warnings, (width,height)


def _pymupdf_export(svg, out, size, dpi, report):
    fitz = pdf_module()
    with fitz.open(stream=svg, filetype='svg') as document:
        pdfdata = document.convert_to_pdf()
    with fitz.open(stream=pdfdata, filetype='pdf') as pdf:
        pdf.save(out/'figure.pdf')
        page = pdf[0]
        report['pdf_page_pt'] = [page.rect.width, page.rect.height]
        report['pdf_fonts'] = [list(font) for font in page.get_fonts(full=True)]
        report['font_embedding'] = [{'name': font[3], 'embedded': bool(pdf.extract_font(font[0])[3]) if font[0] else False} for font in page.get_fonts(full=True)]
        if any(not f['embedded'] for f in report['font_embedding']):
            report['warnings'].append('one or more PDF fonts are not embedded')
        report['warnings'].append('verify PDF font substitution and glyph coverage against the requested font')
        report['pdf_text_characters'] = len(page.get_text().strip())
        if not report['pdf_text_characters']:
            report['warnings'].append('PDF text may be outlined; editable text remains in SVG')
        if max(abs(page.rect.width - size[0]), abs(page.rect.height - size[1])) > .5:
            report['warnings'].append('PDF physical dimensions differ from SVG')
        pix = page.get_pixmap(dpi=int(dpi), alpha=False)
        pix.save(out/'figure.png')
        report['pixels'] = [pix.width, pix.height]
    report['files'] = ['figure.pdf', 'figure.png']
    report['target_dpi'] = dpi
    return True


def _set_png_dpi(out, dpi, report):
    try:
        from PIL import Image
        with Image.open(out/'figure.png') as im:
            im.save(out/'figure.png', dpi=(dpi, dpi))
        with Image.open(out/'figure.png') as im:
            report['recorded_dpi'] = im.info.get('dpi')
            report['color_mode'] = im.mode
            im.verify()
    except ImportError:
        report['warnings'].append('Pillow absent; PNG DPI metadata not independently checked')
    except Exception as exc:
        report['warnings'].append('PNG DPI metadata check failed: ' + str(exc))


def export(svg, out, size, dpi):
    report = {'status': 'failed', 'files': [], 'warnings': [], 'engine': None}
    (out/'figure.svg').write_bytes(svg)
    attempts = []
    if not report.get('files'):
        try:
            _pymupdf_export(svg, out, size, dpi, report)
            _set_png_dpi(out, dpi, report)
            report['engine'] = 'pymupdf'
            report['status'] = 'rendered_requires_visual_review'
        except Exception as exc:
            attempts.append('pymupdf: ' + str(exc))
    if not report.get('files'):
        inkscape = shutil.which('inkscape')
        if inkscape:
            try:
                svg_path = out/'figure.svg'
                a = subprocess.run([inkscape, str(svg_path), '--export-type=pdf', f'--export-filename={out/"figure.pdf"}'], capture_output=True, text=True, timeout=120)
                if a.returncode != 0 or not (out/'figure.pdf').exists():
                    raise RuntimeError((a.stderr or a.stdout or 'unknown inkscape error').strip())
                w_px = int(round(size[0] / 72 * dpi)); h_px = int(round(size[1] / 72 * dpi))
                b = subprocess.run([inkscape, str(svg_path), '--export-type=png', f'--export-filename={out/"figure.png"}', f'--export-width={w_px}', f'--export-height={h_px}'], capture_output=True, text=True, timeout=180)
                if b.returncode != 0 or not (out/'figure.png').exists():
                    raise RuntimeError((b.stderr or b.stdout or 'unknown inkscape png error').strip())
                report['files'] = ['figure.pdf', 'figure.png']
                report['target_dpi'] = dpi
                report['pixels'] = [w_px, h_px]
                _set_png_dpi(out, dpi, report)
                report['engine'] = 'inkscape'
                report['warnings'].append('verify PDF font embedding for inkscape export')
                report['status'] = 'rendered_requires_visual_review'
            except Exception as exc:
                attempts.append('inkscape: ' + str(exc))
        else:
            attempts.append('inkscape: not found on PATH')
    if not report.get('files'):
        try:
            import cairosvg
            cairosvg.svg2pdf(bytestring=svg, write_to=str(out/'figure.pdf'))
            w_px = int(round(size[0] / 72 * dpi)); h_px = int(round(size[1] / 72 * dpi))
            cairosvg.svg2png(bytestring=svg, write_to=str(out/'figure.png'), output_width=w_px, output_height=h_px)
            report['files'] = ['figure.pdf', 'figure.png']
            report['target_dpi'] = dpi
            report['pixels'] = [w_px, h_px]
            _set_png_dpi(out, dpi, report)
            report['engine'] = 'cairosvg'
            report['warnings'].append('verify PDF font embedding for cairosvg export')
            report['status'] = 'rendered_requires_visual_review'
        except ImportError:
            attempts.append('cairosvg: not importable')
        except Exception as exc:
            attempts.append('cairosvg: ' + str(exc))
    if not report.get('files'):
        report['errors'] = attempts
    return report


def build(args):
    out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
    # Never mix a new failed build with old successful files.
    if any((out/name).exists() for name in ('figure.svg','figure.pdf','figure.png','qa.json')):
        raise ValueError('output already contains a build; use a fresh version directory')
    model=read(args.model)
    try:
        errors,warnings,provenance=validate(model,args.source_root)
    except Exception as exc:
        save(out/'qa.json',{'status':'validation_failed','errors':[str(exc)],'visual_review':'not_performed_by_script'})
        raise
    qa={'status':'validation_failed','errors':errors,'warnings':warnings,'scientific_semantics':'requires_source_context_review','visual_review':'not_performed_by_script'}
    delivered_model=copy.deepcopy(model)
    source_hashes={source['id']:source['sha256'] for source in provenance['sources']}
    for source in delivered_model.get('sources',[]):
        if source['id'] in source_hashes:
            source['sha256']=source_hashes[source['id']]
    save(out/'model.json',delivered_model)
    provenance['model_sha256']=digest(Path(args.model).read_bytes()); provenance['changes']=model.get('changes',[])
    save(out/'provenance.json',provenance)
    if errors:
        save(out/'qa.json',qa); print(json.dumps(qa,ensure_ascii=False)); return 2
    try:
        svg,layout,size=render(model)
    except Exception as exc:
        qa['status']='render_failed'; qa['errors'].append(str(exc)); save(out/'qa.json',qa)
        raise
    (out/'figure.svg').write_bytes(svg)
    qa['warnings']+=layout
    qa['export']=export(svg,out,size,model.get('canvas',{}).get('dpi',300))
    qa['status']='partial' if qa['export']['status']=='failed' else 'generated_requires_review'
    qa['artifacts']={p.name:{'bytes':p.stat().st_size,'sha256':digest(p.read_bytes())} for p in out.iterdir() if p.is_file()}
    save(out/'qa.json',qa)
    print(json.dumps({'status':qa['status'],'warnings':qa['warnings'],'out':str(out)},ensure_ascii=False))
    return 3 if qa['status']=='partial' else 0


def patch(args):
    original=read(args.model); model=copy.deepcopy(original); request=read(args.patch)
    if not request.get('reason') or not request.get('operations'):
        raise ValueError('patch reason and operations required')
    semantic={'nodes':{'label','category','group','panel','value','unit'},'edges':{'source','target','type','label','status','uncertainty'},'groups':{'label','parent'}}
    allowed={'nodes':semantic['nodes']|{'x','y','w','h','shape','evidence'},'edges':semantic['edges']|{'via','evidence'},'groups':semantic['groups']|{'evidence'}}
    changes=[]
    for op in request['operations']:
        collection=op['collection']; eid=op['id']; update=op['set']
        if collection not in allowed or not update or set(update)-allowed[collection]:
            raise ValueError('unsupported collection or patch fields')
        candidates=[v for v in model.get(collection,[]) if v['id']==eid]
        if len(candidates)!=1: raise ValueError('patch ID not unique/found: '+eid)
        item=candidates[0]
        if any(k in semantic[collection] and item.get(k)!=v for k,v in update.items()) and not update.get('evidence'):
            raise ValueError('semantic edit requires replacement supporting evidence')
        before=copy.deepcopy(item); item.update(update)
        changes.append({'collection':collection,'id':eid,'before':before,'after':copy.deepcopy(item)})
    model.setdefault('changes',[]).append({'reason':request['reason'],'parent_sha256':digest(Path(args.model).read_bytes()),'operations':changes})
    if Path(args.out).resolve()==Path(args.model).resolve(): raise ValueError('preserve original: output must differ')
    if Path(args.out).exists(): raise ValueError('patch output exists; choose a fresh version path')
    save(args.out,model); print('patch saved; source-context and full build validation required'); return 0


def _check_schema_type(value, typ):
    if typ == 'string':
        return isinstance(value, str)
    if typ == 'number':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if typ == 'integer':
        return isinstance(value, int) and not isinstance(value, bool)
    if typ == 'boolean':
        return isinstance(value, bool)
    if typ == 'null':
        return value is None
    if typ == 'array':
        return isinstance(value, list)
    if typ == 'object':
        return isinstance(value, dict)
    return True


def _stdlib_schema_errors(spec, value, path='result'):
    """Minimal JSON-Schema subset check: required, properties, enum, type, additionalProperties."""
    errors = []
    if not isinstance(spec, dict):
        return errors
    if isinstance(value, dict):
        for key in spec.get('required', []) or []:
            if key not in value:
                errors.append(path + ': missing required key ' + key)
    props = spec.get('properties', {})
    if isinstance(props, dict) and isinstance(value, dict):
        for key, sub in props.items():
            if key not in value:
                continue
            if not isinstance(sub, dict):
                continue
            typ = sub.get('type')
            if isinstance(typ, str) and not _check_schema_type(value[key], typ):
                errors.append(path + '.' + key + ': expected type ' + typ)
            if 'enum' in sub and value[key] not in sub['enum']:
                errors.append(path + '.' + key + ': value not in enum ' + json.dumps(sub['enum']))
            if typ == 'object' and isinstance(value[key], dict):
                errors += _stdlib_schema_errors(sub, value[key], path + '.' + key)
    if spec.get('additionalProperties') is False and isinstance(value, dict):
        allowed = set(props) if isinstance(props, dict) else set()
        for key in value:
            if key not in allowed:
                errors.append(path + ': additional property not allowed: ' + key)
    return errors


def contract(args):
    case,result=read(args.case),read(args.result); errors=[]; notes=[]
    if 'case_id' not in case or result.get('case_id')!=case['case_id']: errors.append('case_id mismatch/missing')
    spec=case.get('output_contract')
    if isinstance(spec,dict) and ('properties' in spec or '$schema' in spec or spec.get('type')=='object'):
        try:
            import jsonschema
            cls=jsonschema.validators.validator_for(spec); cls.check_schema(spec)
            errors += [str(e.message) for e in cls(spec).iter_errors(result)]
        except ImportError:
            errors += _stdlib_schema_errors(spec, result)
            notes.append('jsonschema unavailable; stdlib properties/required/enum/type check used')
    elif isinstance(spec,dict):
        def check_keys(template,value,path='result'):
            if not isinstance(value,dict): errors.append(path+': expected object'); return
            for key,val in template.items():
                if key not in value: errors.append(path+': missing '+key)
                elif isinstance(val,dict): check_keys(val,value[key],path+'.'+key)
        check_keys(spec,result); notes.append('template key check only; types and natural-language requirements need manual review')
    else: errors.append('unrecognized output_contract; inspect actual contract manually')
    def scan_unfilled(value, path='result'):
        if isinstance(value, dict):
            for k, v in value.items():
                scan_unfilled(v, path + '.' + k)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                scan_unfilled(v, path + f'[{i}]')
        elif value == SENTINEL:
            errors.append(path + ': scaffold placeholder still unfilled')
    scan_unfilled(result)
    print(json.dumps({'errors':errors,'notes':notes},ensure_ascii=False)); return 2 if errors else 0


def contains_sentinel(value):
    if value == SENTINEL:
        return True
    if isinstance(value, dict):
        return any(contains_sentinel(v) for v in value.values())
    if isinstance(value, list):
        return any(contains_sentinel(v) for v in value)
    return False


def schema_placeholder(schema):
    if not isinstance(schema, dict):
        return SENTINEL
    if 'const' in schema:
        return schema['const']
    if 'enum' in schema and schema['enum']:
        return SENTINEL
    typ = schema.get('type')
    if isinstance(typ, list):
        typ = typ[0] if typ else None
    if typ == 'object':
        return {k: schema_placeholder(v) for k, v in schema.get('properties', {}).items()} if isinstance(schema.get('properties'), dict) else {}
    if typ == 'array':
        return []
    if typ in ('integer', 'number'):
        return 0
    if typ == 'boolean':
        return False
    if typ == 'null':
        return None
    return SENTINEL


def scaffold(args):
    """Write a typed result.json skeleton from output_contract; never fabricate values."""
    case = read(args.case); out = Path(args.out)
    if out.exists():
        raise ValueError('result output exists; choose a fresh path')
    result = {'case_id': case.get('case_id')}
    notes = {'case_id': case.get('case_id'), 'unfilled': [], 'to_verify': [], 'engine': 'schematic.py scaffold'}
    spec = case.get('output_contract')
    if spec is None:
        notes['note'] = 'no output_contract in case; only case_id was set'
    elif isinstance(spec, dict) and ('properties' in spec or '$schema' in spec or spec.get('type') == 'object'):
        required = spec.get('required', []) if isinstance(spec.get('required'), list) else []
        props = spec.get('properties', {}) if isinstance(spec.get('properties'), dict) else {}
        for key, subschema in props.items():
            if key == 'case_id':
                continue
            placeholder = schema_placeholder(subschema) if isinstance(subschema, dict) else SENTINEL
            result[key] = placeholder
            if contains_sentinel(placeholder):
                notes['unfilled'].append(key)
            elif not isinstance(placeholder, str):
                notes['to_verify'].append(key)
        for key in required:
            if key not in result and key != 'case_id':
                result[key] = SENTINEL
                notes['unfilled'].append(key)
        notes['note'] = 'type defaults are not real values; fill placeholders and verify to_verify fields'
    elif isinstance(spec, dict):
        def fill(t):
            if isinstance(t, dict):
                return {k: fill(v) for k, v in t.items()}
            if isinstance(t, list):
                return [fill(t[0])] if t and isinstance(t[0], dict) else []
            return SENTINEL
        template = fill(spec)
        template.pop('case_id', None)
        result.update(template)
        notes['note'] = 'template fields are placeholders; fill every required field before final result.json'
    else:
        notes['note'] = 'unrecognized output_contract; fill result.json manually'
    save(out, result)
    save(out.parent / (out.name + '.scaffold-notes.json'), notes)
    print(json.dumps({'result': str(out), 'case_id': case.get('case_id'), 'unfilled': notes.get('unfilled', []), 'to_verify': notes.get('to_verify', [])}, ensure_ascii=False))
    return 0


def render_check(args=None):
    """Probe which real renderers and fonts are available, so the agent picks a working path."""
    engines = {}
    try:
        import pymupdf
        engines['pymupdf'] = 'available'
    except ImportError:
        try:
            import fitz
            engines['pymupdf'] = 'available via fitz'
        except ImportError:
            engines['pymupdf'] = 'missing'
    engines['inkscape'] = shutil.which('inkscape') if shutil.which('inkscape') else 'missing'
    try:
        import cairosvg
        engines['cairosvg'] = 'available'
    except ImportError:
        engines['cairosvg'] = 'missing'
    try:
        from PIL import Image
        engines['pillow'] = 'available'
    except ImportError:
        engines['pillow'] = 'missing'
    usable = [k for k in ('pymupdf', 'inkscape', 'cairosvg') if engines.get(k) != 'missing']
    fonts = {}
    fc = shutil.which('fc-list')
    if fc:
        try:
            out = subprocess.run([fc, ':', 'family'], capture_output=True, text=True, timeout=20).stdout
            names = sorted({part.strip() for ln in out.splitlines() for part in ln.split(',') if part.strip()})
            fonts['font_count'] = len(names)
            fonts['families_sample'] = names[:120]
            fonts['cjk_candidates'] = [n for n in names if re.search(r'CJK|Noto Sans SC|SimSun|SimHei|Song|Hei|Source Han|WenQuanYi', n, re.I)][:20]
        except Exception as exc:
            fonts['error'] = str(exc)
    else:
        fonts['note'] = 'fc-list not available; verify glyph coverage visually after export'
    print(json.dumps({'engines': engines, 'usable_renderers': usable, 'fonts': fonts}, ensure_ascii=False))
    return 0


def _svg_summary(path):
    tree = ET.parse(path)
    root = tree.getroot()
    summary = {'ids': [], 'texts': [], 'images': 0, 'fonts': set(), 'markers': []}
    for el in root.iter():
        tag = el.tag
        local_tag = tag.split('}', 1)[-1]
        if el.get('id'):
            summary['ids'].append(el.get('id'))
        if local_tag == 'text':
            full_text = ' '.join(''.join(el.itertext()).split())
            if full_text:
                summary['texts'].append(full_text)
        if local_tag == 'image':
            summary['images'] += 1
        if el.get('font-family'):
            summary['fonts'].add(el.get('font-family'))
        if local_tag == 'marker' and el.get('id'):
            summary['markers'].append(el.get('id'))
    summary['id_count'] = len(summary['ids'])
    summary['text_count'] = len(summary['texts'])
    summary['fonts'] = sorted(summary['fonts'])
    return summary


def svg_inspect(args):
    if not Path(args.svg).is_file():
        raise ValueError('SVG file not found: ' + args.svg)
    print(json.dumps(_svg_summary(args.svg), ensure_ascii=False))
    return 0


def svg_diff(args):
    a = _svg_summary(args.a); b = _svg_summary(args.b)
    a_ids, b_ids = set(a['ids']), set(b['ids'])
    a_txt, b_txt = set(a['texts']), set(b['texts'])
    diff = {
        'id_count': [a['id_count'], b['id_count']],
        'added_ids': sorted(b_ids - a_ids),
        'removed_ids': sorted(a_ids - b_ids),
        'added_texts': sorted(b_txt - a_txt),
        'removed_texts': sorted(a_txt - b_txt),
        'image_count': [a['images'], b['images']],
        'fonts': [a['fonts'], b['fonts']],
        'note': 'lightweight structural diff only; not a pixel-level or scientific-equivalence check',
    }
    print(json.dumps(diff, ensure_ascii=False))
    return 0


def main():
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='command',required=True)
    b=sub.add_parser('build'); b.add_argument('--model',required=True); b.add_argument('--source-root',required=True); b.add_argument('--out',required=True); b.set_defaults(func=build)
    p=sub.add_parser('patch'); p.add_argument('--model',required=True); p.add_argument('--patch',required=True); p.add_argument('--out',required=True); p.set_defaults(func=patch)
    c=sub.add_parser('contract'); c.add_argument('--case',required=True); c.add_argument('--result',required=True); c.set_defaults(func=contract)
    s=sub.add_parser('scaffold'); s.add_argument('--case',required=True); s.add_argument('--out',required=True); s.set_defaults(func=scaffold)
    r=sub.add_parser('rendercheck'); r.set_defaults(func=render_check)
    i=sub.add_parser('svg-inspect'); i.add_argument('--svg',required=True); i.set_defaults(func=svg_inspect)
    d=sub.add_parser('svg-diff'); d.add_argument('--a',required=True); d.add_argument('--b',required=True); d.set_defaults(func=svg_diff)
    args=parser.parse_args()
    try: return args.func(args)
    except Exception as exc:
        print(json.dumps({'status':'failed','error':str(exc)},ensure_ascii=False),file=sys.stderr); return 2


if __name__=='__main__':
    sys.exit(main())
