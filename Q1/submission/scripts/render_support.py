"""Bounded SVG export, real artifact checks and font diagnostics. No network calls."""
import argparse
import copy
from collections import Counter
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET

NS = 'http://www.w3.org/2000/svg'
ENGINES = ('pymupdf', 'inkscape', 'cairosvg')
SAMPLE = '科研示意图 中文 ABC 0123 αβγ Δ μm H₂O x² − ± →'


def dump(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def fitz_module():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        import fitz
        return fitz


def run(command, timeout):
    return subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace',
                          timeout=timeout, check=False,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)


def expected_text(svg):
    root = ET.fromstring(svg)
    return [''.join(e.itertext()) for e in root.iter('{'+NS+'}text')]


def characters(text):
    return Counter(c for c in unicodedata.normalize('NFC', text) if not c.isspace())


def normalized_font(name):
    return re.sub('[^a-z0-9]', '', re.sub(r'^[A-Z]{6}\+', '', name).lower())


def font_matches(requested, actual):
    """Conservative family comparison; never silently equate Arial and Helvetica."""
    req, actual = normalized_font(requested), normalized_font(actual)
    if req == 'sansserif':
        return any(s in actual for s in ('helvetica', 'arial', 'sans', 'yahei', 'heiti'))
    if req == 'serif':
        return ('serif' in actual and 'sans' not in actual) or 'times' in actual or 'song' in actual
    if req == 'monospace':
        return any(s in actual for s in ('mono', 'courier', 'consolas'))
    return actual == req or actual in (req+'regular', req+'bold', req+'italic', req+'bolditalic', req+'roman')


def audit_pdf(path, size, text, family, strict_font=False, require_embedded=False):
    report = {'warnings': [], 'errors': [], 'requested_font': family}
    fonts = []; glyph_zero = None
    try:
        fitz = fitz_module()
    except ImportError:
        fitz = None
    if fitz is not None:
        with fitz.open(path) as doc:
            if doc.page_count != 1:
                raise ValueError('expected one PDF page')
            page = doc[0]; dimensions = [page.rect.width, page.rect.height]
            extracted = page.get_text()
            report['pdf_fonts'] = [list(f) for f in page.get_fonts(full=True)]
            for font in page.get_fonts(full=True):
                fonts.append({'name':font[3], 'embedded':bool(doc.extract_font(font[0])[3]) if font[0] else False})
            spans = page.get_texttrace()
            glyph_zero = sum(c[1] == 0 and c[0] >= 0 and not chr(c[0]).isspace() for span in spans for c in span['chars'])
            report['pdf_decoder'] = 'pymupdf'
    else:
        # Fallback inspection is independent of the SVG conversion backend.
        from pypdf import PdfReader
        doc = PdfReader(str(path), strict=True)
        if len(doc.pages) != 1:
            raise ValueError('expected one PDF page')
        page = doc.pages[0]; unit = float(page.get('/UserUnit', 1))
        dimensions = [float(page.mediabox.width)*unit, float(page.mediabox.height)*unit]
        if int(page.get('/Rotate', 0)) % 180: dimensions.reverse()
        extracted = page.extract_text() or ''
        resources=page.get('/Resources', {})
        if hasattr(resources,'get_object'): resources=resources.get_object()
        font_map=resources.get('/Font', {})
        if hasattr(font_map,'get_object'): font_map=font_map.get_object()
        for ref in font_map.values():
            font = ref.get_object(); descendants = font.get('/DescendantFonts', [])
            target = descendants[0].get_object() if descendants else font
            descriptor = target.get('/FontDescriptor')
            descriptor = descriptor.get_object() if descriptor else {}
            fonts.append({'name':str(font.get('/BaseFont', '')).lstrip('/'), 'embedded':any(k in descriptor for k in ('/FontFile', '/FontFile2', '/FontFile3'))})
        report['pdf_decoder'] = 'pypdf'
        report['warnings'].append('glyph-ID inspection unavailable with pypdf; extracted characters still compared')
    report.update(pdf_page_pt=dimensions, pdf_text_characters=len(extracted.strip()), font_embedding=fonts,
                  actual_fonts=[f['name'] for f in fonts], zero_glyphs=glyph_zero)
    if max(abs(a-b) for a,b in zip(dimensions,size)) > .5:
        report['errors'].append('PDF physical dimensions do not match SVG')
    missing = characters(''.join(text)) - characters(extracted)
    report['missing_characters'] = [{'character':c,'codepoint':f'U+{ord(c):04X}','count':n} for c,n in missing.items()]
    if missing: report['errors'].append('PDF lost or changed source characters (or text extraction failed)')
    if glyph_zero: report['errors'].append('PDF contains .notdef/zero glyphs')
    substitutions = [f['name'] for f in fonts if not font_matches(family, f['name'])]
    report['font_substitutions_or_fallbacks'] = substitutions
    if substitutions:
        message = 'font substitution/fallback: '+', '.join(substitutions)
        report['errors' if strict_font else 'warnings'].append(message)
    if any(not f['embedded'] for f in fonts):
        report['errors' if require_embedded else 'warnings'].append('PDF contains an unembedded font')
    report['font_policy'] = {'strict_font':strict_font, 'require_embedded':require_embedded}
    report['glyph_check'] = 'failed' if missing or glyph_zero else 'text_preserved_visual_review_required'
    return report


def audit_png(path, size, dpi):
    # Pillow is a small shared validation dependency, not a second SVG renderer.
    from PIL import Image
    with Image.open(path) as image:
        image.load()
        if image.format != 'PNG': raise ValueError('output is not a decoded PNG')
        pixels = list(image.size)
        if any(abs(p - pt*dpi/72) > 2 for p,pt in zip(pixels,size)):
            raise ValueError('PNG dimensions do not match physical size and DPI')
        rgb = image.convert('RGB')
        if all(lo == hi for lo,hi in rgb.getextrema()): raise ValueError('PNG is blank/constant color')
        # Preserve pixels; set metadata, then reopen and verify the encoded file.
        image.save(path, dpi=(dpi,dpi))
    with Image.open(path) as image:
        recorded = image.info.get('dpi'); mode = image.mode; image.verify()
    if not recorded or any(abs(v-dpi) > .1 for v in recorded): raise ValueError('PNG DPI metadata missing or wrong')
    return {'pixels':pixels,'recorded_dpi':list(recorded),'color_mode':mode,'png_decoded':True}


def render_backend(engine, svg_path, directory, size, dpi, timeout):
    pdf, png = directory/'figure.pdf', directory/'figure.png'
    if engine == 'pymupdf':
        fitz = fitz_module()
        with fitz.open(svg_path) as document: pdf.write_bytes(document.convert_to_pdf())
        with fitz.open(pdf) as document:
            document[0].get_pixmap(matrix=fitz.Matrix(dpi/72,dpi/72), alpha=False).save(png)
        return str(getattr(fitz,'__version__',getattr(fitz,'VersionBind','unknown')))
    if engine == 'inkscape':
        executable = shutil.which('inkscape')
        if not executable: raise RuntimeError('Inkscape executable not found')
        version = run([executable, '--version'], min(5,timeout/5))
        for kind in ('pdf', 'png'):
            command = [executable, str(svg_path), '--export-area-page', '--export-type='+kind,
                       '--export-filename='+str(directory/('figure.'+kind))]
            if kind == 'png': command.append('--export-dpi='+str(dpi))
            completed = run(command, max(1,timeout/3))
            if completed.returncode: raise RuntimeError('Inkscape '+kind+': '+completed.stderr[-1500:])
        return version.stdout.strip()[:200]
    if engine == 'cairosvg':
        import cairosvg  # Importing can fail even with package installed: Cairo DLL is external.
        cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf))
        cairosvg.svg2png(url=str(svg_path), write_to=str(png),
                        output_width=round(size[0]*dpi/72), output_height=round(size[1]*dpi/72))
        return cairosvg.__version__
    raise ValueError('unknown renderer: '+engine)


def worker(request_path):
    request = json.loads(Path(request_path).read_text(encoding='utf-8'))
    directory = Path(request_path).parent
    report = {'status':'failed', 'warnings':[], 'errors':[]}
    try:
        version = render_backend(request['engine'], directory/'source.svg', directory,
                                 request['size'], request['dpi'], request['timeout'])
        report['renderer_version'] = version
        for filename, signature in (('figure.pdf', b'%PDF-'), ('figure.png', b'\x89PNG\r\n\x1a\n')):
            data = (directory/filename).read_bytes()
            if len(data) < 100 or not data.startswith(signature): raise ValueError('invalid or empty '+filename)
        report.update(audit_png(directory/'figure.png', request['size'], request['dpi']))
        report.update(audit_pdf(directory/'figure.pdf', request['size'], request['text'], request['font'],
                                request['strict_font'], request['require_embedded']))
        report['target_dpi'] = request['dpi']
        report['status'] = 'failed' if report['errors'] else 'rendered_requires_visual_review'
    except Exception as exc:
        report['errors'].append(type(exc).__name__+': '+str(exc)[:2000])
    dump(directory/'report.json', report)
    return 0 if report['status'] != 'failed' else 2


def publish_pair(directory, out):
    """Publish validated files with inherited destination ACLs; undo our partial writes."""
    created, pending_files = [], []
    try:
        for filename in ('figure.pdf','figure.png'):
            final=out/filename
            if final.exists(): raise ValueError('destination appeared during export: '+filename)
            pending=out/('.'+filename+'.pending')
            with pending.open('xb') as handle:
                pending_files.append(pending)
                handle.write((directory/filename).read_bytes())
            os.replace(pending,final); created.append(final)
    except Exception:
        # Only explicit files made by this invocation, never pre-existing user files.
        for path in created+pending_files:
            if path.parent.resolve()==out.resolve() and path.exists(): path.unlink()
        raise


def export_svg(svg, out, size, dpi, *, engines=ENGINES, timeout=30, font='sans-serif', strict_font=False, require_embedded=False):
    out = Path(out); out.mkdir(parents=True,exist_ok=True)
    report = {'status':'failed','files':[],'warnings':[],'attempts':[],'source_svg_sha256':hashlib.sha256(svg).hexdigest()}
    if any((out/name).exists() for name in ('figure.pdf','figure.png')):
        report['error']='refusing existing exports; use a new output directory'; return report
    if not engines or len(set(engines)) != len(engines) or any(e not in ENGINES for e in engines):
        report['error']='invalid or duplicate renderer list'; return report
    if not all(isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in (*size,dpi,timeout)):
        report['error']='dimensions, DPI and timeout must be finite and positive'; return report
    if dpi > 2400 or not 1 <= timeout <= 60 or size[0]*size[1]*(dpi/72)**2 > 40_000_000:
        report['error']='export exceeds 2400 DPI, 40M pixels or 1–60 seconds per renderer'; return report
    try: text = expected_text(svg)
    except Exception as exc: report['error']='invalid SVG: '+str(exc); return report
    for engine in engines:
        start = time.monotonic()
        # A failed backend cannot contaminate the next attempt or final filenames.
        with tempfile.TemporaryDirectory(prefix='.render-',dir=out) as temporary:
            directory = Path(temporary); (directory/'source.svg').write_bytes(svg)
            request = {'engine':engine,'size':list(size),'dpi':dpi,'timeout':timeout,'text':text,
                       'font':font,'strict_font':strict_font,'require_embedded':require_embedded}
            dump(directory/'request.json',request)
            attempt = {'renderer':engine,'status':'failed'}
            try:
                completed = run([sys.executable,str(Path(__file__).resolve()),'_worker',str(directory/'request.json')], timeout)
                if (directory/'report.json').is_file():
                    details = json.loads((directory/'report.json').read_text(encoding='utf-8'))
                    attempt.update(details)
                if completed.returncode and not attempt.get('errors'):
                    attempt['errors'] = ['worker exit '+str(completed.returncode)+': '+completed.stderr[-1500:]]
                if completed.returncode == 0 and attempt['status'] == 'rendered_requires_visual_review':
                    publish_pair(directory,out)
                    attempt['seconds']=round(time.monotonic()-start,3); report['attempts'].append(attempt)
                    report.update(copy.deepcopy({k:v for k,v in attempt.items() if k not in ('renderer','seconds')}))
                    report.update(renderer=engine,files=['figure.pdf','figure.png'])
                    report['artifacts']={name:{'sha256':hashlib.sha256((out/name).read_bytes()).hexdigest(),'bytes':(out/name).stat().st_size} for name in report['files']}
                    return report
            except subprocess.TimeoutExpired:
                attempt.update(status='timeout',errors=[f'renderer exceeded {timeout} seconds'])
            except Exception as exc:
                attempt.update(status='failed',errors=[type(exc).__name__+': '+str(exc)[:1500]])
            attempt['seconds']=round(time.monotonic()-start,3); report['attempts'].append(attempt)
    report['error']='No renderer produced a verified PDF/PNG pair; retain SVG as partial output. See attempts.'
    return report


def font_probe(family, text, font_file=None):
    """Selected face coverage is distinct from renderer fallback and actual PDF checks."""
    report={'requested_family':family,'status':'unresolved','warnings':[]}
    path=Path(font_file) if font_file else None
    if path is None and os.name == 'nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts') as key:
                index=0
                target={'sans-serif':'Arial','serif':'Times New Roman','monospace':'Consolas'}.get(family,family)
                while True:
                    try: name,value,_=winreg.EnumValue(key,index); index+=1
                    except OSError: break
                    if name.split(' (')[0].casefold()==target.casefold():
                        path=Path(value)
                        if not path.is_absolute(): path=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/path
                        report['resolved_family']=name; break
        except OSError as exc: report['warnings'].append(str(exc))
    if path is None and shutil.which('fc-match'):
        try:
            result=run([shutil.which('fc-match'),'-f','%{family}\n%{file}\n',family],5)
            lines=result.stdout.strip().splitlines()
            if result.returncode==0 and len(lines)>=2:
                report['resolved_family']=lines[0]; path=Path(lines[1])
                if not any(font_matches(family,f) for f in lines[0].split(',')):
                    report['warnings'].append('fontconfig substituted a different family')
            else: report['warnings'].append('fc-match failed: '+result.stderr[-400:])
        except Exception as exc: report['warnings'].append('fc-match unavailable: '+str(exc))
    if path is None:
        report['warnings'].append('font file unresolved; inspect actual renderer fonts with doctor/build'); return report
    report['font_file']=str(path)
    try:
        raw=path.read_bytes(); report['font_sha256']=hashlib.sha256(raw).hexdigest()
        try:
            f=fitz_module().Font(fontfile=str(path))
            missing=[c for c in characters(text) if not f.has_glyph(ord(c),fallback=False)]
            report['face']=f.name; report['coverage_checker']='pymupdf'
        except ImportError:
            from fontTools.ttLib import TTFont
            with TTFont(path,fontNumber=0) as f:
                cmap=f.getBestCmap() or {}; missing=[c for c in characters(text) if ord(c) not in cmap]
            report['coverage_checker']='fonttools'
        report['missing_in_selected_face']=[{'character':c,'codepoint':f'U+{ord(c):04X}'} for c in missing]
        report['status']='missing_glyphs_in_selected_face' if missing else 'selected_face_covers_sample'
        report['warnings'].append('face coverage does not prove the SVG backend will select this file; check exported PDF and PNG')
    except Exception as exc:
        report['status']='inspection_failed'; report['warnings'].append(str(exc))
    return report


def doctor(args):
    out=Path(args.out)
    if out.exists() and any(out.iterdir()): raise ValueError('doctor requires a fresh output directory')
    out.mkdir(parents=True,exist_ok=True)
    family=args.font
    model=json.loads(Path(args.model).read_text(encoding='utf-8-sig')) if args.model else None
    if model: family=model.get('canvas',{}).get('font',family)
    lines=['Render / glyph check',args.sample_text or SAMPLE]
    if model:
        strings=[model.get('title',''),model.get('note','')]+[str(n.get('label','')) for n in model.get('nodes',[])]+[str(n.get('value',''))+' '+str(n.get('unit','')) for n in model.get('nodes',[])]+[str(e.get('label','')) for e in model.get('edges',[])]+[str(g.get('label','')) for g in model.get('groups',[])]
        chars=''.join(sorted(set(''.join(strings))))
        lines += [chars[i:i+35] for i in range(0,len(chars),35)]
    size=(480,max(110,len(lines)*24+24))
    svg=ET.Element('{'+NS+'}svg',{'width':str(size[0])+'pt','height':str(size[1])+'pt','viewBox':f'0 0 {size[0]} {size[1]}'})
    ET.SubElement(svg,'{'+NS+'}rect',{'width':'100%','height':'100%','fill':'white'})
    for index,line in enumerate(lines):
        ET.SubElement(svg,'{'+NS+'}text',{'x':'16','y':str(28+24*index),'font-size':'13','font-family':family}).text=line
    data=ET.tostring(svg,encoding='utf-8',xml_declaration=True); (out/'probe.svg').write_bytes(data)
    resources=[]
    paths=[Path(args.resources)] if args.resources else [Path('/input/environment/resources.yaml'),Path('/app/environment/resources.yaml'),Path('environment/resources.yaml')]
    for path in paths:
        if path.is_file():
            raw=path.read_bytes(); resources.append({'path':str(path.resolve()),'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    report=export_svg(data,out,size,150,engines=args.renderers.split(','),timeout=args.render_timeout,
                      font=family,strict_font=args.strict_font,require_embedded=args.require_embedded_fonts)
    report.update(resources=resources,font_probe=font_probe(family,' '.join(lines),args.font_file),
                  environment_note='Manifest presence is recorded only; actual rendering determines usability. No installations performed.')
    if not resources: report['warnings'].append('environment/resources.yaml not found; read actual case environment when available')
    dump(out/'doctor.json',report)
    print(json.dumps({'status':report['status'],'renderer':report.get('renderer'),'report':str(out/'doctor.json')},ensure_ascii=True))
    return 3 if report['status']=='failed' else 0


def add_options(parser):
    parser.add_argument('--renderers',default=','.join(ENGINES),help='ordered subset: pymupdf,inkscape,cairosvg')
    parser.add_argument('--render-timeout',type=float,default=30,help='1–60 seconds per backend; default 30')
    parser.add_argument('--strict-font',action='store_true',help='reject substituted/fallback PDF fonts')
    parser.add_argument('--require-embedded-fonts',action='store_true',help='reject unembedded PDF fonts')


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='_worker':
        sys.exit(worker(sys.argv[2]))
    raise SystemExit('Use schematic.py doctor or build.')
