#!/usr/bin/env python3
"""Self-check for Source Trace Schematic. Run from the skill root:

    python -m unittest tests.test_schematic -v
"""
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMATIC = ROOT / 'scripts' / 'schematic.py'
EXAMPLE_ROOT = ROOT / 'examples'


def run(*args):
    return subprocess.run(
        [sys.executable, str(SCHEMATIC), *args],
        cwd=str(ROOT), capture_output=True, text=True,
    )


class BuildTests(unittest.TestCase):
    def test_demo_build_makes_editable_svg(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            r = run('build', '--model', str(EXAMPLE_ROOT / 'demo.json'),
                    '--source-root', str(EXAMPLE_ROOT), '--out', str(out))
            # Export may fail without an installed renderer; the SVG must still exist.
            self.assertIn(r.returncode, (0, 3), r.stderr)
            self.assertTrue((out / 'figure.svg').exists())
            self.assertTrue((out / 'model.json').exists())
            self.assertTrue((out / 'provenance.json').exists())
            qa = json.loads((out / 'qa.json').read_text(encoding='utf-8'))
            self.assertEqual(qa['errors'], [])
            svg = (out / 'figure.svg').read_text(encoding='utf-8')
            self.assertIn('id="input"', svg)
            self.assertIn('data-relation="inhibition"', svg)

    def test_fabricated_quote_is_rejected(self):
        model = json.loads((EXAMPLE_ROOT / 'demo.json').read_text(encoding='utf-8'))
        model['nodes'][0]['evidence'][0]['quote'] = 'this sentence is not in the source'
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            bad = td / 'bad.json'
            bad.write_text(json.dumps(model), encoding='utf-8')
            out = td / 'out'
            r = run('build', '--model', str(bad), '--source-root', str(EXAMPLE_ROOT), '--out', str(out))
            self.assertEqual(r.returncode, 2)
            self.assertFalse((out / 'figure.svg').exists())

    def test_multi_panel_build(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            r = run('build', '--model', str(EXAMPLE_ROOT / 'demo-multi.json'),
                    '--source-root', str(EXAMPLE_ROOT), '--out', str(out))
            self.assertIn(r.returncode, (0, 3), r.stderr)
            svg = (out / 'figure.svg').read_text(encoding='utf-8')
            self.assertIn('id="panel-a"', svg)
            self.assertIn('id="panel-b"', svg)


class PatchTests(unittest.TestCase):
    def test_geometry_patch_succeeds(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'v2.json'
            r = run('patch', '--model', str(EXAMPLE_ROOT / 'demo.json'),
                    '--patch', str(EXAMPLE_ROOT / 'layout-patch.json'), '--out', str(out))
            self.assertEqual(r.returncode, 0, r.stderr)
            model = json.loads(out.read_text(encoding='utf-8'))
            self.assertTrue(model['changes'])
            output = next(n for n in model['nodes'] if n['id'] == 'output')
            self.assertEqual(output['h'], 60)

    def test_semantic_patch_requires_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            patch = td / 'semantic.json'
            patch.write_text(json.dumps({'reason': 'rename', 'operations': [
                {'collection': 'nodes', 'id': 'input', 'set': {'label': 'X'}}]}), encoding='utf-8')
            r = run('patch', '--model', str(EXAMPLE_ROOT / 'demo.json'),
                    '--patch', str(patch), '--out', str(td / 'out.json'))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('supporting evidence', r.stderr)


class ContractTests(unittest.TestCase):
    def test_template_scaffold_and_sentinel_guard(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            case = td / 'case.json'
            case.write_text(json.dumps({
                'case_id': 'case-001',
                'output_contract': {'figure_id': '', 'status': ''},
            }), encoding='utf-8')
            result = td / 'result.json'
            r = run('scaffold', '--case', str(case), '--out', str(result))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(result.exists())
            self.assertEqual(json.loads(result.read_text(encoding='utf-8'))['case_id'], 'case-001')
            # Unfilled placeholders must fail contract, not pass silently.
            r = run('contract', '--case', str(case), '--result', str(result))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('still unfilled', r.stdout)
            # Filling placeholders must pass.
            filled = json.loads(result.read_text(encoding='utf-8'))
            filled['figure_id'] = 'figure.svg'
            filled['status'] = 'done'
            result.write_text(json.dumps(filled), encoding='utf-8')
            r = run('contract', '--case', str(case), '--result', str(result))
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_scaffold_records_nonstring_to_verify(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            case = td / 'case.json'
            case.write_text(json.dumps({
                'case_id': 'case-002',
                'output_contract': {
                    '$schema': 'http://json-schema.org/draft-07/schema#',
                    'type': 'object',
                    'required': ['case_id', 'figure_id', 'count'],
                    'properties': {
                        'case_id': {'type': 'string'},
                        'figure_id': {'type': 'string'},
                        'count': {'type': 'integer'},
                    },
                },
            }), encoding='utf-8')
            result = td / 'result.json'
            run('scaffold', '--case', str(case), '--out', str(result))
            notes = json.loads((td / 'result.json.scaffold-notes.json').read_text(encoding='utf-8'))
            self.assertIn('figure_id', notes['unfilled'])
            self.assertIn('count', notes['to_verify'])


class ReviewFeedbackTests(unittest.TestCase):
    def test_mixed_panel_node_is_validation_error(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            model = json.loads((EXAMPLE_ROOT / 'demo-multi.json').read_text(encoding='utf-8'))
            for n in model['nodes']:
                if n['id'] == 'output':
                    del n['panel']
            bad = td / 'mixed.json'
            bad.write_text(json.dumps(model), encoding='utf-8')
            r = run('build', '--model', str(bad), '--source-root', str(EXAMPLE_ROOT), '--out', str(td / 'out'))
            self.assertEqual(r.returncode, 2)
            self.assertIn('missing panel', r.stdout)

    def test_multi_panel_group_does_not_overlap_panel(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            r = run('build', '--model', str(EXAMPLE_ROOT / 'demo-multi.json'),
                    '--source-root', str(EXAMPLE_ROOT), '--out', str(out))
            self.assertIn(r.returncode, (0, 3), r.stderr)
            qa = json.loads((out / 'qa.json').read_text(encoding='utf-8'))
            self.assertFalse(any('overlaps panel' in w for w in qa['warnings']))

    def test_rendercheck_excludes_pillow(self):
        r = run('rendercheck')
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertNotIn('pillow', out['usable_renderers'])

    def test_svg_inspect_and_diff(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            a = td / 'a.svg'
            a.write_text('<svg xmlns="http://www.w3.org/2000/svg"><g id="n1"><text>a</text></g></svg>', encoding='utf-8')
            b = td / 'b.svg'
            b.write_text('<svg xmlns="http://www.w3.org/2000/svg"><g id="n2"><text>b</text></g></svg>', encoding='utf-8')
            r = run('svg-inspect', '--svg', str(a))
            self.assertEqual(r.returncode, 0, r.stderr)
            r = run('svg-diff', '--a', str(a), '--b', str(b))
            self.assertEqual(r.returncode, 0, r.stderr)
            diff = json.loads(r.stdout)
            self.assertIn('n2', diff['added_ids'])
            self.assertIn('n1', diff['removed_ids'])

    def test_bidirectional_edges_separate(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            model = json.loads((EXAMPLE_ROOT / 'demo.json').read_text(encoding='utf-8'))
            model['edges'].append({
                'id': 'back',
                'source': 'relay',
                'target': 'input',
                'type': 'inhibition',
                'evidence': model['edges'][0]['evidence'],
            })
            mpath = td / 'bidir.json'
            mpath.write_text(json.dumps(model), encoding='utf-8')
            out = td / 'out'
            r = run('build', '--model', str(mpath), '--source-root', str(EXAMPLE_ROOT), '--out', str(out))
            self.assertIn(r.returncode, (0, 3), r.stderr)
            root = ET.fromstring((out / 'figure.svg').read_text(encoding='utf-8'))
            ys = {}
            for g in root.iter('{http://www.w3.org/2000/svg}g'):
                if g.get('id') in ('activate', 'back'):
                    pl = g.find('{http://www.w3.org/2000/svg}polyline')
                    ys[g.get('id')] = [float(pt.split(',')[1]) for pt in pl.get('points').split()]
            self.assertEqual(set(ys.keys()), {'activate', 'back'})
            self.assertNotAlmostEqual(ys['activate'][0], ys['back'][0], places=2)

    def test_empty_panel_does_not_crash(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            model = json.loads((EXAMPLE_ROOT / 'demo-multi.json').read_text(encoding='utf-8'))
            model['panels'].append({'id': 'c', 'label': 'c'})
            mpath = td / 'empty_panel.json'
            mpath.write_text(json.dumps(model), encoding='utf-8')
            out = td / 'out'
            r = run('build', '--model', str(mpath), '--source-root', str(EXAMPLE_ROOT), '--out', str(out))
            self.assertIn(r.returncode, (0, 3), r.stderr)
            qa = json.loads((out / 'qa.json').read_text(encoding='utf-8'))
            self.assertTrue(any('panel c: no nodes assigned' in w for w in qa['warnings']))

    def test_scaffold_string_enum_not_silently_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            case = td / 'case.json'
            case.write_text(json.dumps({
                'case_id': 'case-enum',
                'output_contract': {
                    'type': 'object',
                    'required': ['case_id', 'status'],
                    'properties': {
                        'case_id': {'type': 'string'},
                        'status': {'type': 'string', 'enum': ['completed', 'failed']},
                    },
                },
            }), encoding='utf-8')
            result = td / 'result.json'
            r = run('scaffold', '--case', str(case), '--out', str(result))
            self.assertEqual(r.returncode, 0, r.stderr)
            notes = json.loads((td / 'result.json.scaffold-notes.json').read_text(encoding='utf-8'))
            self.assertIn('status', notes['unfilled'])
            r = run('contract', '--case', str(case), '--result', str(result))
            self.assertNotEqual(r.returncode, 0)
            filled = json.loads(result.read_text(encoding='utf-8'))
            filled['status'] = 'completed'
            result.write_text(json.dumps(filled), encoding='utf-8')
            r = run('contract', '--case', str(case), '--result', str(result))
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_patch_node_shape_succeeds(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            patch = td / 'shape.json'
            patch.write_text(json.dumps({
                'reason': 'use ellipse for input state',
                'operations': [{'collection': 'nodes', 'id': 'input', 'set': {'shape': 'ellipse'}}],
            }), encoding='utf-8')
            out = td / 'v2.json'
            r = run('patch', '--model', str(EXAMPLE_ROOT / 'demo.json'), '--patch', str(patch), '--out', str(out))
            self.assertEqual(r.returncode, 0, r.stderr)
            model = json.loads(out.read_text(encoding='utf-8'))
            inp = next(n for n in model['nodes'] if n['id'] == 'input')
            self.assertEqual(inp['shape'], 'ellipse')

    def test_svg_inspect_reads_tspan_and_unnamespaced(self):
        with tempfile.TemporaryDirectory() as td:
            svg = Path(td) / 'tspan.svg'
            svg.write_text('<svg><text id="t1"><tspan>Hello</tspan> <tspan>World</tspan></text></svg>', encoding='utf-8')
            r = run('svg-inspect', '--svg', str(svg))
            self.assertEqual(r.returncode, 0, r.stderr)
            info = json.loads(r.stdout)
            self.assertEqual(info['text_count'], 1)
            self.assertIn('Hello World', info['texts'])

    def test_dark_fill_uses_light_text(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            model = json.loads((EXAMPLE_ROOT / 'demo.json').read_text(encoding='utf-8'))
            model['categories']['Signal'] = '#000000'
            mpath = td / 'dark.json'
            mpath.write_text(json.dumps(model), encoding='utf-8')
            out = td / 'out'
            r = run('build', '--model', str(mpath), '--source-root', str(EXAMPLE_ROOT), '--out', str(out))
            self.assertIn(r.returncode, (0, 3), r.stderr)
            root = ET.fromstring((out / 'figure.svg').read_text(encoding='utf-8'))
            inp = next(g for g in root.iter('{http://www.w3.org/2000/svg}g') if g.get('id') == 'input')
            txt = inp.find('{http://www.w3.org/2000/svg}text')
            self.assertEqual(txt.get('fill'), '#FFFFFF')


if __name__ == '__main__':
    unittest.main()