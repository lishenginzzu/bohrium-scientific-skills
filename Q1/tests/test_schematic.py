"""Synthetic behavioral checks; not official competition cases or baseline results."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parents[1]
SK = BASE / 'submission'
spec = importlib.util.spec_from_file_location('schematic', SK / 'scripts/schematic.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
import render_support as rendering


class SchematicChecks(unittest.TestCase):
    def setUp(self):
        self.model = s.read(SK/'examples/demo.json')

    def errors(self):
        return s.validate(self.model, SK/'examples')[0]

    def test_valid_source_links(self):
        self.assertEqual(self.errors(), [])

    def test_false_quote_rejected(self):
        self.model['edges'][0]['evidence'][0]['quote'] = 'Input inhibits Relay.'
        self.assertTrue(any('quote not found' in e for e in self.errors()))

    def test_missing_source_rejected(self):
        self.model['sources'][0]['path'] = 'absent.txt'
        self.assertTrue(self.errors())

    def test_source_escape_rejected(self):
        self.model['sources'][0]['path'] = '../SKILL.md'
        self.assertTrue(any('escapes root' in e for e in self.errors()))

    def test_changed_source_lock_rejected(self):
        self.model['sources'][0]['sha256'] = '0'*64
        self.assertTrue(any('hash changed' in e for e in self.errors()))

    def test_duplicate_id_rejected(self):
        self.model['edges'][0]['id'] = 'input'
        self.assertTrue(any('duplicate' in e for e in self.errors()))

    def test_missing_evidence_rejected(self):
        self.model['nodes'][0]['evidence'] = []
        self.assertTrue(any('missing evidence' in e for e in self.errors()))

    def test_dangling_edge_rejected(self):
        self.model['edges'][0]['target'] = 'absent'
        self.assertTrue(any('dangling' in e for e in self.errors()))

    def test_unknown_relation_rejected(self):
        self.model['edges'][0]['type'] = 'looks-causal'
        self.assertTrue(any('unknown relation' in e for e in self.errors()))

    def test_containment_cycle_rejected(self):
        self.model['groups'][0]['parent'] = 'module'
        self.assertTrue(any('cycle' in e for e in self.errors()))

    def test_missing_group_rejected(self):
        self.model['nodes'][0]['group'] = 'missing'
        self.assertTrue(any('missing group' in e for e in self.errors()))

    def test_legend_mapping_required(self):
        self.model['nodes'][0]['category'] = 'new-category'
        self.assertTrue(any('mapping' in e for e in self.errors()))

    def test_unit_required(self):
        self.model['nodes'][0]['value'] = 12
        self.assertTrue(any('value and unit' in e for e in self.errors()))

    def test_uncertainty_explanation_required(self):
        self.model['edges'][0]['status'] = 'uncertain'
        self.assertTrue(any('explanation' in e for e in self.errors()))

    def test_visual_evidence_needs_review(self):
        self.model['nodes'][0]['evidence'] = [{'source':'s1','kind':'visual','locator':'line 2','observation':'an arrow'}]
        self.assertTrue(any('review' in e for e in self.errors()))

    def test_svg_inhibition_gap_and_editable_text(self):
        raw,warnings,size = s.render(self.model)
        root=ET.fromstring(raw); ns={'s':s.NS}
        edge=root.find(".//s:g[@id='inhibit']",ns)
        bar=edge.find('s:line',ns)
        self.assertLess(float(bar.get('x1')), self.model['nodes'][2]['x']-2)
        self.assertIsNone(edge.find('s:polygon',ns))
        self.assertGreater(len(root.findall('.//s:text',ns)), 5)
        self.assertEqual(warnings, [])

    def test_unused_category_excluded_from_legend(self):
        self.model['categories']['UNUSED']='#FFFFFF'
        raw,_,_=s.render(self.model)
        self.assertNotIn(b'UNUSED',raw)

    def test_overlap_and_crossing_detected(self):
        self.model['nodes'][2].update(x=150,y=100,w=30)
        self.model['edges'][0]['via']=[[180,127]]
        _,warnings,_=s.render(self.model)
        self.assertTrue(any('crosses unrelated node' in w for w in warnings))

    def test_cycle_fallback_is_explicit(self):
        self.model['edges'].append(dict(self.model['edges'][0],id='feedback',source='output',target='input'))
        _,warnings,_=s.render(self.model)
        self.assertTrue(any('cycle' in w for w in warnings))

    def test_cosmetic_patch_preserves_semantics_and_provenance(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'v2.json'
            s.patch(argparse.Namespace(model=SK/'examples/demo.json',patch=SK/'examples/layout-patch.json',out=out))
            changed=s.read(out)
            self.assertEqual(changed['edges'],self.model['edges'])
            self.assertEqual(changed['sources'],self.model['sources'])
            self.assertEqual(changed['nodes'][2]['evidence'],self.model['nodes'][2]['evidence'])
            self.assertEqual(changed['nodes'][2]['h'],60)
            self.assertEqual(len(changed['changes'][0]['parent_sha256']),64)

    def test_semantic_patch_without_evidence_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            patch=Path(d)/'patch.json'
            s.save(patch,{'reason':'change relation','operations':[{'collection':'edges','id':'inhibit','set':{'type':'activation'}}]})
            with self.assertRaisesRegex(ValueError,'evidence'):
                s.patch(argparse.Namespace(model=SK/'examples/demo.json',patch=patch,out=Path(d)/'out.json'))

    def test_real_render_and_dimensions(self):
        with tempfile.TemporaryDirectory() as d:
            raw,_,size=s.render(self.model)
            result=s.export(raw,Path(d),size,300)
            self.assertEqual(result['status'],'rendered_requires_visual_review')
            self.assertTrue((Path(d)/'figure.pdf').read_bytes().startswith(b'%PDF'))
            self.assertTrue((Path(d)/'figure.png').read_bytes().startswith(b'\x89PNG'))
            self.assertLess(abs(result['pixels'][0]-180/25.4*300),2)
            self.assertGreater(result['pdf_text_characters'],40)

    def test_contract_rejects_missing_nested_field(self):
        with tempfile.TemporaryDirectory() as d:
            c,r=Path(d)/'case.json',Path(d)/'result.json'
            s.save(c,{'case_id':'synthetic','output_contract':{'figure':{'source':'path','preview':'path'}}})
            s.save(r,{'case_id':'synthetic','figure':{'source':'f.svg'}})
            self.assertEqual(s.contract(argparse.Namespace(case=c,result=r)),2)

    def test_contract_schema_checks_type(self):
        with tempfile.TemporaryDirectory() as d:
            c,r=Path(d)/'case.json',Path(d)/'result.json'
            s.save(c,{'case_id':'synthetic','output_contract':{'type':'object','required':['case_id','files'],'properties':{'case_id':{'type':'string'},'files':{'type':'array'}}}})
            s.save(r,{'case_id':'synthetic','files':'not-an-array'})
            self.assertEqual(s.contract(argparse.Namespace(case=c,result=r)),2)

    def test_stale_output_refused(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/'figure.png').write_bytes(b'stale')
            with self.assertRaisesRegex(ValueError,'already contains'):
                s.build(argparse.Namespace(model=SK/'examples/demo.json',source_root=SK/'examples',out=d))

    def test_invalid_waypoint_rejected_before_render(self):
        self.model['edges'][0]['via'] = [[1, float('nan')]]
        self.assertTrue(any('finite' in e for e in self.errors()))

    def test_delivered_source_hash_lock_detects_later_change(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/'source.txt'
            source.write_bytes((SK/'examples/source.txt').read_bytes())
            s.build(argparse.Namespace(model=SK/'examples/demo.json',source_root=root,out=root/'build'))
            delivered=s.read(root/'build/model.json')
            self.assertEqual(delivered['sources'][0]['sha256'],s.digest(source.read_bytes()))
            source.write_text(source.read_text(encoding='utf-8')+'\nA changed source.',encoding='utf-8')
            errors,_,_=s.validate(delivered,root)
            self.assertTrue(any('hash changed' in e for e in errors))

    def test_pdf_page_evidence_checked_on_actual_page(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); fitz=s.pdf_module()
            with fitz.open() as pdf:
                pdf.new_page().insert_text((30,40),'Input activates Relay.')
                pdf.new_page().insert_text((30,40),'Relay inhibits Output.')
                pdf.save(root/'material.pdf')
            model={'version':1,'title':'PDF extraction test','sources':[{'id':'pdf','path':'material.pdf'}],
                   'nodes':[{'id':'input','label':'Input','evidence':[{'source':'pdf','page':1,'locator':'page 1, line 1','quote':'Input activates Relay.'}]}], 'edges':[]}
            errors,_,_=s.validate(model,root); self.assertEqual(errors,[])
            model['nodes'][0]['evidence'][0]['page']=2
            errors,_,_=s.validate(model,root)
            self.assertTrue(any('quote not found' in e for e in errors))

    def test_text_font_is_explicit_and_pdf_is_sans(self):
        raw,_,size=s.render(self.model)
        root=ET.fromstring(raw)
        self.assertTrue(all(t.get('font-family')=='sans-serif' for t in root.iter('{'+s.NS+'}text')))
        with tempfile.TemporaryDirectory() as d:
            report=s.export(raw,Path(d),size,150,engines=('pymupdf',))
            self.assertEqual(report['status'],'rendered_requires_visual_review')
            self.assertFalse(any('Times' in name for name in report['actual_fonts']))
            self.assertEqual(report['missing_characters'],[])

    def test_cjk_greek_and_superscripts_survive_real_export(self):
        raw='<svg xmlns="http://www.w3.org/2000/svg" width="400pt" height="80pt"><rect width="100%" height="100%" fill="white"/><text x="10" y="30" font-size="14" font-family="sans-serif">科研示意图 αβγ μm H₂O x² −</text></svg>'.encode()
        with tempfile.TemporaryDirectory() as d:
            report=s.export(raw,Path(d),(400,80),150,engines=('pymupdf',))
            self.assertEqual(report['status'],'rendered_requires_visual_review')
            self.assertEqual(report['missing_characters'],[])
            self.assertEqual(report['zero_glyphs'],0)
            self.assertTrue(report['font_substitutions_or_fallbacks'])

    def test_unknown_font_rejected_in_strict_mode(self):
        self.model['canvas']['font']='FontThatDoesNotExistForTest'
        raw,_,size=s.render(self.model)
        with tempfile.TemporaryDirectory() as d:
            report=s.export(raw,Path(d),size,150,engines=('pymupdf',),font=self.model['canvas']['font'],strict_font=True)
            self.assertEqual(report['status'],'failed')
            self.assertTrue(report['attempts'][0]['font_substitutions_or_fallbacks'])
            self.assertFalse((Path(d)/'figure.pdf').exists())

    def test_lost_character_rejects_preview(self):
        raw='<svg xmlns="http://www.w3.org/2000/svg" width="150pt" height="80pt"><text x="10" y="30" font-size="14">Test \U0010FFFF</text></svg>'.encode()
        with tempfile.TemporaryDirectory() as d:
            report=s.export(raw,Path(d),(150,80),100,engines=('pymupdf',))
            self.assertEqual(report['status'],'failed')
            self.assertTrue(report['attempts'][0].get('missing_characters') or report['attempts'][0].get('zero_glyphs'))

    def test_timeout_falls_through_to_actual_renderer(self):
        raw,_,size=s.render(self.model); original_run=rendering.run
        calls=[]
        def first_times_out(command,timeout):
            calls.append(command)
            if len(calls)==1: raise subprocess.TimeoutExpired(command,timeout)
            return original_run(command,timeout)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rendering,'run',side_effect=first_times_out):
            report=s.export(raw,Path(d),size,150,engines=('inkscape','pymupdf'))
            self.assertEqual(report['renderer'],'pymupdf')
            self.assertEqual(report['attempts'][0]['status'],'timeout')
            self.assertEqual(report['status'],'rendered_requires_visual_review')

    def test_failed_attempt_files_cannot_be_promoted(self):
        raw,_,size=s.render(self.model); original_run=rendering.run; calls=[]
        def first_crashes(command,timeout):
            calls.append(command)
            if len(calls)==1:
                directory=Path(command[-1]).parent
                (directory/'figure.pdf').write_bytes(b'%PDF-broken')
                return subprocess.CompletedProcess(command,2,'','simulated renderer crash')
            return original_run(command,timeout)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rendering,'run',side_effect=first_crashes):
            report=s.export(raw,Path(d),size,150,engines=('inkscape','pymupdf'))
            self.assertEqual(report['renderer'],'pymupdf')
            self.assertNotEqual((Path(d)/'figure.pdf').read_bytes(),b'%PDF-broken')

    def test_all_renderers_fail_leaves_no_final_preview(self):
        raw,_,size=s.render(self.model)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rendering,'run',side_effect=RuntimeError('backend unavailable')):
            report=s.export(raw,Path(d),size,150)
            self.assertEqual(len(report['attempts']),3)
            self.assertEqual(report['status'],'failed')
            self.assertEqual(list(Path(d).iterdir()),[])

    def test_oversized_raster_blocked_before_process(self):
        raw,_,_=s.render(self.model)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rendering,'run') as launch:
            report=s.export(raw,Path(d),(10000,10000),300)
            self.assertEqual(report['status'],'failed'); launch.assert_not_called()

    def test_blank_png_rejected(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'blank.png'; Image.new('RGB',(100,100),'white').save(path)
            with self.assertRaisesRegex(ValueError,'blank'):
                rendering.audit_png(path,(72,72),100)

    def test_wrong_png_dimensions_rejected(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'wrong.png'; Image.new('RGB',(99,99),'white').save(path)
            with self.assertRaisesRegex(ValueError,'dimensions'):
                rendering.audit_png(path,(72,72),150)

    def test_existing_export_is_preserved(self):
        raw,_,size=s.render(self.model)
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'figure.pdf'; target.write_bytes(b'existing')
            report=s.export(raw,Path(d),size,150)
            self.assertEqual(report['status'],'failed'); self.assertEqual(target.read_bytes(),b'existing')

    def test_font_file_probe_reports_real_glyph_gaps(self):
        with tempfile.TemporaryDirectory() as d:
            fitz=s.pdf_module(); path=Path(d)/'font.bin'
            path.write_bytes(fitz.Font('helv').buffer)
            report=rendering.font_probe('Helvetica','A中',str(path))
            self.assertEqual(report['status'],'missing_glyphs_in_selected_face')
            self.assertIn('中',[x['character'] for x in report['missing_in_selected_face']])

    def test_pdf_dimensions_and_required_embedding(self):
        with tempfile.TemporaryDirectory() as d:
            fitz=s.pdf_module(); path=Path(d)/'test.pdf'
            with fitz.open() as pdf:
                pdf.new_page(width=100,height=100).insert_text((10,20),'ABC'); pdf.save(path)
            report=rendering.audit_pdf(path,(200,100),['ABC'],'sans-serif',require_embedded=True)
            self.assertTrue(any('dimensions' in e for e in report['errors']))
            self.assertTrue(any('unembedded' in e for e in report['errors']))

    @unittest.skipUnless(importlib.util.find_spec('pypdf'),'pypdf optional auditor not installed')
    def test_pypdf_inspection_without_mupdf(self):
        raw,_,size=s.render(self.model)
        with tempfile.TemporaryDirectory() as d:
            directory=Path(d)
            s.export(raw,directory,size,150,engines=('pymupdf',))
            with mock.patch.object(rendering,'fitz_module',side_effect=ImportError('simulate no PyMuPDF inspector')):
                report=rendering.audit_pdf(directory/'figure.pdf',size,rendering.expected_text(raw),'sans-serif')
            self.assertEqual(report['pdf_decoder'],'pypdf')
            self.assertEqual(report['errors'],[])
            self.assertIsNone(report['zero_glyphs'])

    def test_failed_pair_publication_removes_own_partial_files(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/'source'; target=root/'target'; source.mkdir(); target.mkdir()
            (source/'figure.pdf').write_bytes(b'pdf'); (source/'figure.png').write_bytes(b'png')
            (target/'keep.txt').write_text('existing',encoding='utf-8')
            original=rendering.os.replace; count=[]
            def fail_second(a,b):
                count.append(a)
                if len(count)==2: raise OSError('simulated publication failure')
                return original(a,b)
            with mock.patch.object(rendering.os,'replace',side_effect=fail_second):
                with self.assertRaises(OSError): rendering.publish_pair(source,target)
            self.assertEqual([f.name for f in target.iterdir()],['keep.txt'])

    def test_publication_error_cannot_report_success(self):
        raw,_,size=s.render(self.model)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rendering,'publish_pair',side_effect=OSError('simulated permission failure')):
            report=s.export(raw,Path(d),size,150,engines=('pymupdf',))
            self.assertEqual(report['status'],'failed')
            self.assertEqual(report['attempts'][0]['status'],'failed')
            self.assertEqual(report['files'],[])


if __name__=='__main__':
    unittest.main(verbosity=2)
