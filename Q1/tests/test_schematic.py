"""Synthetic behavioral checks; not official competition cases or baseline results."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parents[1]
SK = BASE / 'submission'
spec = importlib.util.spec_from_file_location('schematic', SK / 'scripts/schematic.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)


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


if __name__=='__main__':
    unittest.main(verbosity=2)
