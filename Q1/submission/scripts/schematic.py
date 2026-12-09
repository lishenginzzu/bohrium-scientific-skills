#!/usr/bin/env python3
"""Evidence-linked editable SVG. Core is stdlib; optional real PDF/PNG export."""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET

# Also support importlib-based harnesses that do not add the sibling directory.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

NS = 'http://www.w3.org/2000/svg'
INK = 'http://www.inkscape.org/namespaces/inkscape'
ET.register_namespace('', NS)
TYPES = {'activation', 'inhibition', 'flow', 'association', 'temporal'}
ID = re.compile(r'^[A-Za-z_][A-Za-z0-9_.-]*$')
COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')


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
    canvas = model.get('canvas', {})
    if 'font' in canvas and (not isinstance(canvas['font'], str) or not canvas['font'].strip()):
        fail('canvas font must be a nonempty family name')
    for key in ('strict_font', 'require_embedded_fonts'):
        if key in canvas and not isinstance(canvas[key], bool): fail('canvas '+key+' must be boolean')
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


def label(parent, text, x, y, size, anchor='middle', **attrs):
    node = child(parent, 'text', x=x, y=y, font_size=size, text_anchor=anchor, fill='#172536', **attrs)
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


def render(model):
    warnings = []
    canvas = model.get('canvas', {})
    width = canvas.get('width_mm', 180) * 72 / 25.4
    fs, stroke = canvas.get('font_size', 9), canvas.get('stroke_width', 1.2)
    if fs < canvas.get('min_font_size', 7): warnings.append('font smaller than requested minimum')
    nodes = model['nodes']; byid = {n['id']: n for n in nodes}
    ranks = {n['id']: 0 for n in nodes}
    indegree = {n['id']: 0 for n in nodes}; adjacency = {n['id']: [] for n in nodes}
    for edge in model.get('edges', []):
        if edge['type'] != 'association':
            adjacency[edge['source']].append(edge['target']); indegree[edge['target']] += 1
    queue = [key for key, deg in indegree.items() if deg == 0]; done = []
    while queue:
        key = queue.pop(0); done.append(key)
        for target in adjacency[key]:
            ranks[target] = max(ranks[target], ranks[key]+1); indegree[target] -= 1
            if indegree[target] == 0: queue.append(target)
    if len(done) != len(nodes):
        warnings.append('cycle: grid fallback, visually review and route feedback edges')
        ranks = {n['id']: i % 3 for i, n in enumerate(nodes)}
    cols = max(ranks.values())+1
    if cols > 4 and any('x' not in n for n in nodes):
        warnings.append('many ranks: consider manual layout or multiple panels')
    col_width = (width - 64) / max(cols, 1); counts = {}; boxes = {}; lines = {}
    for n in nodes:
        rank = ranks[n['id']]; row = counts.get(rank, 0); counts[rank] = row + 1
        w = n.get('w', max(48, min(122, col_width-28)))
        txt = n['label'] + ('\n' + str(n['value']) + ' ' + str(n['unit']) if 'value' in n else '')
        lines[n['id']] = wrapped(txt, w-16, fs)
        h = n.get('h', max(48, len(lines[n['id']])*fs*1.3+20))
        boxes[n['id']] = (n.get('x', 32+rank*col_width), n.get('y', 90+row*100), w, h)
        if len(lines[n['id']])*fs*1.3 > h-12: warnings.append(n['id']+': label overflow')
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
    used_categories = list(dict.fromkeys(n['category'] for n in nodes if n.get('category')))
    used_types = list(dict.fromkeys(e['type'] for e in model.get('edges', [])))
    legend_y = max(b[1]+b[3] for b in list(boxes.values())+list(gboxes.values()))+30
    legend_lines = len(used_categories)+len(used_types)+int(any(e.get('status') == 'uncertain' for e in model.get('edges', [])))
    note_lines = wrapped(model.get('note', ''), width-50, fs-1) if model.get('note') else []
    natural_height = legend_y+legend_lines*18+len(note_lines)*14+28
    height = canvas.get('height_mm', natural_height*25.4/72)*72/25.4
    if height < natural_height: warnings.append('canvas height clips content/legend; increase height or edit layout')
    for key, box in {**boxes, **gboxes}.items():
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
        while current: ancestors.add(current); current = groups[current].get('parent')
        for gid, box in gboxes.items():
            if gid not in ancestors and overlaps(boxes[n['id']], box): warnings.append(f'{n["id"]}: overlaps unrelated group {gid}')
    root = ET.Element('{'+NS+'}svg', {'width':f'{width*25.4/72:.6f}mm', 'height':f'{height*25.4/72:.6f}mm', 'viewBox':f'0 0 {width} {height}', 'font-family':canvas.get('font', 'sans-serif')})
    child(root, 'title').text = model['title']
    child(root, 'desc').text = 'Source-linked editable scientific schematic; see provenance.json. Geometry checks do not prove scientific meaning.'
    child(root, 'rect', width=width, height=height, fill='white')
    layers = {name: child(root, 'g', id='layer-'+name) for name in ('groups', 'edges', 'nodes', 'labels', 'legend')}
    for name, layer in layers.items():
        layer.set('{'+INK+'}groupmode', 'layer'); layer.set('{'+INK+'}label', name)
    title = (model.get('panel', '')+'  '+model['title']).strip()
    for i, line in enumerate(wrapped(title, width-48, fs+3)):
        label(layers['labels'], line, 24, 28+i*(fs+5), fs+3, 'start', font_weight='bold')
        if 28+i*(fs+5) > 60: warnings.append('title intrudes into figure area')
    # Parent boxes precede children so nested compartments remain visible.
    def depth(gid):
        return 1+depth(groups[gid]['parent']) if groups[gid].get('parent') else 0
    for gid in sorted(groups, key=depth):
        x,y,w,h = gboxes[gid]
        g = child(layers['groups'], 'g', id=gid, data_evidence=json.dumps(groups[gid]['evidence'], ensure_ascii=False))
        child(g, 'rect', x=x,y=y,width=w,height=h,rx=8,fill='#F7F9FC',stroke='#98A9BA',stroke_width=0.8)
        label(g, groups[gid]['label'], x+9,y+16,fs-1,'start')
        if text_width(groups[gid]['label'], fs-1) > w-18: warnings.append(gid+': group label overflow')
    def line_mark(parent, points, typ, uncertain=False, line_id=None):
        attrs = {'fill':'none','stroke':'#334C61','stroke_width':stroke,'stroke_linejoin':'round'}
        if uncertain: attrs['stroke_dasharray']='4 3'
        child(parent,'polyline',points=' '.join(f'{x:.3f},{y:.3f}' for x,y in points),**attrs)
        x,y = points[-1]; px,py = points[-2]; angle=math.atan2(y-py,x-px)
        ux,uy=math.cos(angle),math.sin(angle); vx,vy=-uy,ux
        if typ == 'inhibition':
            child(parent,'line',x1=x+vx*5,y1=y+vy*5,x2=x-vx*5,y2=y-vy*5,stroke='#334C61',stroke_width=stroke+0.5)
        elif typ != 'association':
            p=[(x,y),(x-ux*7+vx*3.3,y-uy*7+vy*3.3),(x-ux*7-vx*3.3,y-uy*7-vy*3.3)]
            child(parent,'polygon',points=' '.join(f'{a},{b}' for a,b in p),fill='#334C61')
    for edge in model.get('edges', []):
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
        child(g,'rect',x=x,y=y,width=w,height=h,rx=6,fill=fill,stroke='#536A80',stroke_width=stroke)
        for i,line in enumerate(lines[n['id']]):
            label(g,line,x+w/2,y+h/2+(i-(len(lines[n['id']])-1)/2)*fs*1.3+fs*.35,fs)
    yy=legend_y
    for category in used_categories:
        val=model['categories'][category]; col=val['color'] if isinstance(val,dict) else val
        txt=val.get('label',category) if isinstance(val,dict) else category
        child(layers['legend'],'rect',x=24,y=yy-9,width=12,height=10,fill=col,stroke='#536A80',stroke_width=.7)
        label(layers['legend'],txt,44,yy,fs-1,'start'); yy+=18
    for typ in used_types:
        line_mark(layers['legend'],[(24,yy-3),(50,yy-3)],typ)
        label(layers['legend'],typ,60,yy,fs-1,'start'); yy+=18
    if any(e.get('status')=='uncertain' for e in model.get('edges',[])):
        child(layers['legend'],'line',x1=24,y1=yy-3,x2=50,y2=yy-3,stroke='#334C61',stroke_dasharray='4 3')
        label(layers['legend'],'uncertain relationship',60,yy,fs-1,'start'); yy+=18
    for line in note_lines:
        label(layers['legend'],line,24,yy+8,fs-1,'start'); yy+=14
    # Some SVG converters ignore a family inherited only from the root element.
    # Keep live text, but give every text object an explicit presentation attribute.
    for text in root.iter('{'+NS+'}text'):
        text.set('font-family', canvas.get('font', 'sans-serif'))
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), warnings, (width,height)


def export(svg, out, size, dpi, **options):
    from render_support import export_svg
    return export_svg(svg, out, size, dpi, **options)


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
    canvas=model.get('canvas',{})
    qa['export']=export(svg,out,size,canvas.get('dpi',300),
                        engines=getattr(args,'renderers','pymupdf,inkscape,cairosvg').split(','),
                        timeout=getattr(args,'render_timeout',30),font=canvas.get('font','sans-serif'),
                        strict_font=getattr(args,'strict_font',False) or canvas.get('strict_font',False),
                        require_embedded=getattr(args,'require_embedded_fonts',False) or canvas.get('require_embedded_fonts',False))
    qa['status']='partial' if qa['export']['status']=='failed' else 'generated_requires_review'
    qa['artifacts']={p.name:{'bytes':p.stat().st_size,'sha256':digest(p.read_bytes())} for p in out.iterdir() if p.is_file()}
    save(out/'qa.json',qa)
    print(json.dumps({'status':qa['status'],'warnings':qa['warnings'],'out':str(out)},ensure_ascii=False))
    return 3 if qa['status']=='partial' else 0


def patch(args):
    original=read(args.model); model=copy.deepcopy(original); request=read(args.patch)
    if not request.get('reason') or not request.get('operations'):
        raise ValueError('patch reason and operations required')
    semantic={'nodes':{'label','category','group','value','unit'},'edges':{'source','target','type','label','status','uncertainty'},'groups':{'label','parent'}}
    allowed={'nodes':semantic['nodes']|{'x','y','w','h','evidence'},'edges':semantic['edges']|{'via','evidence'},'groups':semantic['groups']|{'evidence'}}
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


def contract(args):
    case,result=read(args.case),read(args.result); errors=[]; notes=[]
    if 'case_id' not in case or result.get('case_id')!=case['case_id']: errors.append('case_id mismatch/missing')
    spec=case.get('output_contract')
    if isinstance(spec,dict) and ('properties' in spec or '$schema' in spec or spec.get('type')=='object'):
        try:
            import jsonschema
            cls=jsonschema.validators.validator_for(spec); cls.check_schema(spec)
            errors += [str(e.message) for e in cls(spec).iter_errors(result)]
        except ImportError: errors.append('jsonschema unavailable; schema validation not performed')
    elif isinstance(spec,dict):
        def check_keys(template,value,path='result'):
            if not isinstance(value,dict): errors.append(path+': expected object'); return
            for key,val in template.items():
                if key not in value: errors.append(path+': missing '+key)
                elif isinstance(val,dict): check_keys(val,value[key],path+'.'+key)
        check_keys(spec,result); notes.append('template key check only; types and natural-language requirements need manual review')
    else: errors.append('unrecognized output_contract; inspect actual contract manually')
    print(json.dumps({'errors':errors,'notes':notes},ensure_ascii=False)); return 2 if errors else 0


def main():
    from render_support import add_options, doctor, font_probe, dump
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='command',required=True)
    b=sub.add_parser('build'); b.add_argument('--model',required=True); b.add_argument('--source-root',required=True); b.add_argument('--out',required=True); b.set_defaults(func=build)
    add_options(b)
    d=sub.add_parser('doctor',help='real PDF/PNG smoke test and font diagnostics')
    d.add_argument('--out',required=True); d.add_argument('--model'); d.add_argument('--resources')
    d.add_argument('--font',default='sans-serif'); d.add_argument('--font-file')
    d.add_argument('--sample-text',help='override default CJK/Greek/math sample; model characters are still included')
    add_options(d); d.set_defaults(func=doctor)
    f=sub.add_parser('font-check',help='inspect selected font face glyph coverage; does not render')
    f.add_argument('--font',default='sans-serif'); f.add_argument('--font-file')
    f.add_argument('--text',default='科研示意图 ABC αβγ μm H₂O x² −'); f.add_argument('--out',required=True)
    def check_font(args):
        if Path(args.out).exists(): raise ValueError('font report exists; use a fresh output path')
        report=font_probe(args.font,args.text,args.font_file); dump(args.out,report)
        print(json.dumps(report,ensure_ascii=True))
        return 0 if report['status']=='selected_face_covers_sample' else 3
    f.set_defaults(func=check_font)
    p=sub.add_parser('patch'); p.add_argument('--model',required=True); p.add_argument('--patch',required=True); p.add_argument('--out',required=True); p.set_defaults(func=patch)
    c=sub.add_parser('contract'); c.add_argument('--case',required=True); c.add_argument('--result',required=True); c.set_defaults(func=contract)
    args=parser.parse_args()
    try: return args.func(args)
    except Exception as exc:
        print(json.dumps({'status':'failed','error':str(exc)},ensure_ascii=False),file=sys.stderr); return 2


if __name__=='__main__':
    sys.exit(main())
