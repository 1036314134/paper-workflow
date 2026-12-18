#!/usr/bin/env python3
"""Standard-library regression tests; only temporary synthetic PPTX files change."""
import base64
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.dom import minidom
from xml.sax.saxutils import escape
import zipfile

import native_objects as n
import audit_pptx_style as audit

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jCXkAAAAASUVORK5CYII=')
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><path d="M0 0H8V8Z"/></svg>'


def shape(ident, name, text='', kind='rect', x=95250):
    return f'''<p:sp><p:nvSpPr><p:cNvPr id="{ident}" name="{escape(name)}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="{x}" y="95250"/><a:ext cx="952500" cy="190500"/></a:xfrm><a:prstGeom prst="{kind}"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr sz="1800" b="1"><a:latin typeface="Arial"/></a:rPr><a:t>{escape(text)}</a:t></a:r></a:p></p:txBody></p:sp>'''


def fixture(path, interleaved=False, arrow=None, bad_target=False, duplicate_ids=False):
    first = shape(2, 'icon::part_a', 'Data α', x=95250)
    second = shape(2 if duplicate_ids else 3, 'icon::part_b', 'ABbest', x=1143000)
    middle = shape(4, 'short_arrow', kind='rightArrow', x=2190750)
    members = first + middle + second if interleaved else first + second + middle
    arrow_xml = f'<a:{arrow} type="triangle"/>' if arrow else ''
    connector = f'''<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="5" name="feedback"/><p:cNvCxnSpPr><a:stCxn id="2" idx="3"/><a:endCxn id="{'999' if bad_target else '3'}" idx="1"/></p:cNvCxnSpPr><p:nvPr/></p:nvCxnSpPr><p:spPr><a:xfrm><a:off x="1047750" y="190500"/><a:ext cx="95250" cy="1"/></a:xfrm><a:prstGeom prst="line"><a:avLst/></a:prstGeom><a:ln w="19050">{arrow_xml}</a:ln></p:spPr></p:cxnSp>'''
    picture = '''<p:pic><p:nvPicPr><p:cNvPr id="6" name="heatmap"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="95250" y="952500"/><a:ext cx="952500" cy="952500"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'''
    slide = f'''<p:sld xmlns:p="{n.NS['p']}" xmlns:a="{n.NS['a']}" xmlns:r="{n.NS['r']}"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{members}{connector}{picture}</p:spTree></p:cSld></p:sld>'''
    files = {
        '[Content_Types].xml': f'''<Types xmlns="{n.NS['ct']}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/><Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/></Types>''',
        '_rels/.rels': f'''<Relationships xmlns="{n.NS['rel']}"><Relationship Id="rId1" Type="{n.NS['r']}/officeDocument" Target="ppt/presentation.xml"/></Relationships>''',
        'ppt/presentation.xml': f'''<p:presentation xmlns:p="{n.NS['p']}" xmlns:r="{n.NS['r']}"><p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst><p:sldSz cx="9144000" cy="4572000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>''',
        'ppt/_rels/presentation.xml.rels': f'''<Relationships xmlns="{n.NS['rel']}"><Relationship Id="rId1" Type="{n.NS['r']}/slide" Target="slides/slide1.xml"/></Relationships>''',
        'ppt/slides/slide1.xml': slide,
        'ppt/slides/_rels/slide1.xml.rels': f'''<Relationships xmlns="{n.NS['rel']}"><Relationship Id="rId1" Type="{n.IMAGE_REL}" Target="../media/image1.png"/></Relationships>''',
        'ppt/media/image1.png': PNG,
    }
    with zipfile.ZipFile(path, 'w') as archive:
        for key, value in files.items():
            archive.writestr(key, value)


def read_slide(path):
    with zipfile.ZipFile(path) as archive:
        return minidom.parseString(archive.read('ppt/slides/slide1.xml'))


def texts(doc):
    return ''.join(t.firstChild.data if t.firstChild else '' for t in n.descendants(doc, 'a', 't'))


class NativeObjectsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source, self.output = self.root / 'source.pptx', self.root / 'result.pptx'
        fixture(self.source)

    def tearDown(self):
        self.tmp.cleanup()

    def map_file(self, name, content):
        path = self.root / name
        path.write_text(json.dumps(content))
        return path

    def test_group_preserves_text_coordinates_ids_and_is_idempotent(self):
        before = read_slide(self.source)
        before_shapes = {n.object_name(s): s.toxml() for s in n.descendants(before, 'p', 'sp')}
        result = n.package(self.source, self.output)
        after = read_slide(self.output)
        self.assertTrue(result['passed'])
        self.assertEqual(texts(before), texts(after))
        self.assertEqual(before_shapes, {n.object_name(s): s.toxml() for s in n.descendants(after, 'p', 'sp')})
        group = n.descendants(after, 'p', 'grpSp')[0]
        xf = n.direct(n.direct(group, 'p', 'grpSpPr'), 'a', 'xfrm')
        for a, b, keys in [('off', 'chOff', ['x', 'y']), ('ext', 'chExt', ['cx', 'cy'])]:
            for key in keys:
                self.assertEqual(n.direct(xf, 'a', a).getAttribute(key), n.direct(xf, 'a', b).getAttribute(key))
        second = self.root / 'second.pptx'
        result2 = n.package(self.output, second)
        self.assertEqual(result2['created_groups'], [])
        self.assertEqual(len(n.descendants(read_slide(second), 'p', 'grpSp')), 1)

    def test_svg_keeps_fallback_and_svg_bytes(self):
        (self.root / 'plot.svg').write_bytes(SVG)
        svg_map = self.map_file('svg.json', {'heatmap': 'plot.svg'})
        result = n.package(self.source, self.output, svg_map_path=svg_map)
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(archive.read('ppt/media/image1.png'), PNG)
            self.assertEqual(archive.read(result['embedded_svgs'][0]['media']), SVG)
        self.assertEqual(len(n.descendants(read_slide(self.output), 'p', 'pic')), 1)
        self.assertEqual(len(n.descendants(read_slide(self.output), 'asvg', 'svgBlip')), 1)
        second = self.root / 'second.pptx'
        n.package(self.output, second, svg_map_path=svg_map)
        self.assertEqual(len(n.descendants(read_slide(second), 'asvg', 'svgBlip')), 1)

    def test_routes_remain_native_connector_and_keep_arrow_and_refs(self):
        fixture(self.source, arrow='tailEnd')
        route = self.map_file('route.json', {'feedback': {'points': [[110,20],[120,20],[120,50],[180,50]]}})
        result = n.package(self.source, self.output, route_map_path=route)
        doc = read_slide(self.output)
        connectors = n.descendants(doc, 'p', 'cxnSp')
        self.assertEqual(len(connectors), 1)
        self.assertEqual(n.cnvpr(connectors[0]).getAttribute('id'), '5')
        self.assertEqual(n.descendants(connectors[0], 'a', 'prstGeom')[0].getAttribute('prst'), 'bentConnector3')
        self.assertEqual(n.descendants(connectors[0], 'a', 'tailEnd')[0].getAttribute('type'), 'triangle')
        self.assertEqual(n.descendants(connectors[0], 'a', 'stCxn')[0].getAttribute('id'), '2')
        self.assertLess(result['routed_connectors'][0]['max_vertex_error_px'], .01)
        self.assertEqual(len(n.descendants(doc, 'p', 'sp')), 3)

    def test_vertical_route_optional_anchor_is_native_and_repeatable(self):
        route = self.map_file('route.json', {'feedback': {'points': [[110,20],[110,40],[140,40],[140,50]], 'start_anchor': {'side': 'bottom'}}})
        result = n.package(self.source, self.output, route_map_path=route)
        self.assertEqual(result['routed_connectors'][0]['rotation_degrees'], 90)
        self.assertEqual(len(n.descendants(read_slide(self.output), 'p', 'cxnSp')), 1)
        second = self.root / 'second.pptx'
        n.package(self.output, second, route_map_path=route)
        self.assertEqual(sum(n.object_name(s).endswith('__route_start_anchor') for s in n.descendants(read_slide(second), 'p', 'sp')), 1)

    def test_arrowless_line_and_native_block_arrow_are_legal(self):
        result = n.package(self.source, self.output)
        self.assertTrue(result['passed'])
        self.assertTrue(any('no explicit arrow' in warning for warning in result['warnings']))
        self.assertTrue(result['slides'][0]['native_block_arrows'])
        self.assertFalse(any('triangle' in warning for warning in result['warnings']))
        self.assertEqual(result['errors'], [])
        restricted = self.root / 'restricted.pptx'
        with self.assertRaisesRegex(ValueError, 'Audit failed'):
            n.package(self.source, restricted, require_end_arrows=True)
        self.assertFalse(restricted.exists())
        fixture(self.source, arrow='headEnd')
        n.package(self.source, restricted, require_end_arrows=True)

    def test_overwrite_requires_opt_in_and_failures_keep_existing_bytes(self):
        original = self.source.read_bytes()
        with self.assertRaisesRegex(ValueError, 'In-place'):
            n.package(self.source, self.source)
        self.assertEqual(self.source.read_bytes(), original)
        self.output.write_bytes(b'old output')
        with self.assertRaises(FileExistsError):
            n.package(self.source, self.output)
        self.assertEqual(self.output.read_bytes(), b'old output')
        with self.assertRaisesRegex(ValueError, 'Audit failed'):
            n.package(self.source, self.output, expected_ratio=3, overwrite=True)
        self.assertEqual(self.output.read_bytes(), b'old output')
        self.assertFalse(list(self.root.glob('.*.tmp')))
        n.package(self.source, self.output, overwrite=True)
        with zipfile.ZipFile(self.output) as archive:
            self.assertIsNone(archive.testzip())

    def test_interleaved_groups_are_rejected_by_default(self):
        fixture(self.source, interleaved=True)
        with self.assertRaisesRegex(ValueError, 'interleaved'):
            n.package(self.source, self.output)
        self.assertFalse(self.output.exists())
        result = n.package(self.source, self.output, allow_interleaved_groups=True)
        self.assertTrue(any('z-order' in warning for warning in result['warnings']))

    def test_unmatched_maps_fail_without_artifact(self):
        (self.root / 'plot.svg').write_bytes(SVG)
        bad_svg = self.map_file('svg.json', {'missing': 'plot.svg'})
        bad_route = self.map_file('routes.json', {'missing': [[10,10],[20,10],[20,20]]})
        bad_sub = self.map_file('subs.json', {'Qbest': {'base':'Q', 'subscript':'best'}})
        for key, value in [('svg_map_path', bad_svg), ('route_map_path', bad_route), ('subscript_map_path', bad_sub)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'did not match'):
                n.package(self.source, self.output, **{key:value})
            self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob('.*.tmp')))

    def test_audit_errors_are_rejected_before_writing(self):
        for options in [{'bad_target':True}, {'duplicate_ids':True}]:
            fixture(self.source, **options)
            with self.assertRaisesRegex(ValueError, 'Audit failed'):
                n.package(self.source, self.output)
            self.assertFalse(self.output.exists())

    def test_generic_subscripts_keep_text_and_multicharacter_base(self):
        submap = self.map_file('subs.json', {'ABbest': {'base':'AB', 'subscript':'best'}})
        before = read_slide(self.source)
        result = n.package(self.source, self.output, subscript_map_path=submap)
        doc = read_slide(self.output)
        self.assertEqual(texts(doc), texts(before))
        self.assertEqual(len(result['formatted_subscripts']), 1)
        runs = n.descendants(doc, 'a', 'r')
        best = next(r for r in runs if n.direct(r, 'a', 't').firstChild.data == 'best')
        self.assertEqual(n.direct(best, 'a', 'rPr').getAttribute('baseline'), '-25000')
        self.assertEqual(n.direct(best, 'a', 'rPr').getAttribute('sz'), '1260')
        self.assertEqual(n.direct(best, 'a', 'rPr').getAttribute('b'), '1')

    def test_slide_selectors_follow_presentation_order(self):
        _, files = n.read_pptx(self.source)
        files['ppt/slides/slide2.xml'] = files['ppt/slides/slide1.xml']
        files['ppt/slides/_rels/slide2.xml.rels'] = files['ppt/slides/_rels/slide1.xml.rels']
        files['ppt/presentation.xml'] = files['ppt/presentation.xml'].replace(
            b'<p:sldId id="256" r:id="rId1"/>',
            b'<p:sldId id="257" r:id="rId2"/><p:sldId id="256" r:id="rId1"/>')
        rel = f'<Relationship Id="rId2" Type="{n.NS["r"]}/slide" Target="slides/slide2.xml"/>'
        files['ppt/_rels/presentation.xml.rels'] = files['ppt/_rels/presentation.xml.rels'].replace(
            b'</Relationships>', rel.encode() + b'</Relationships>')
        with zipfile.ZipFile(self.source, 'w') as archive:
            for name, payload in files.items():
                archive.writestr(name, payload)
        route = self.map_file('route.json', [{'name':'feedback', 'slide':1,
            'points':[[110,20],[120,20],[120,50]]}])
        result = n.package(self.source, self.output, route_map_path=route)
        self.assertEqual(result['slides'][0]['part'], 'ppt/slides/slide2.xml')
        self.assertEqual(result['slides'][0]['connector_details'][0]['geometry'], 'bentConnector2')
        self.assertEqual(result['slides'][1]['connector_details'][0]['geometry'], 'line')

    def test_cli_audit_only_is_read_only(self):
        original = self.source.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = n.main([str(self.source), '--audit-only', '--strict'])
            failure = n.main([str(self.source), '--audit-only', '--strict', '--require-end-arrows'])
        self.assertEqual(code, 0)
        self.assertEqual(failure, 2)
        self.assertEqual(self.source.read_bytes(), original)


class StyleAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'audit.pptx'
        border = '<a:ln w="2540"><a:solidFill><a:srgbClr val="112233"/></a:solidFill></a:ln>'
        self.nodes = ''.join(
            shape(i + 2, f'node{i}', 'Label')
            .replace('Arial', f'Family{i % 3}').replace('sz="1800"', f'sz="{900 + i * 100}"')
            .replace('</p:spPr>', border + '</p:spPr>')
            for i in range(8)
        )
        self.write_slide(self.nodes)

    def write_slide(self, nodes):
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('ppt/presentation.xml', f'<p:presentation xmlns:p="{n.NS["p"]}"/>')
            archive.writestr('ppt/slides/slide1.xml',
                             f'<p:sld xmlns:p="{n.NS["p"]}" xmlns:a="{n.NS["a"]}">'
                             f'<p:cSld><p:spTree>{nodes}</p:spTree></p:cSld></p:sld>')

    def test_no_implicit_limits_for_default_draft_or_local_style(self):
        spec = {'kind': 'concept', 'flow': 'vertical'}
        with patch('figure_profiles.resolve', return_value={'visual': spec}):
            for style in [None, spec, 'Local']:
                with self.subTest(style=style):
                    report = audit.audit_pptx(self.path, style=style)
                    self.assertEqual(report['errors'], [])
                    self.assertEqual(report['warnings'], [])
                    self.assertEqual(len(report['non_math_font_families']), 3)
                    self.assertEqual(len(report['base_font_sizes_pt']), 8)

    def test_explicit_limits_and_declared_shape_are_independent(self):
        for field, limit, expected in [('max_base_tiers', 4, 'font sizes'),
                                       ('max_non_math_fonts', 1, 'font families'),
                                       ('min_stroke_pt', 1, 'thin stroke')]:
            with self.subTest(field=field):
                warnings = audit.audit_pptx(self.path, **{field: limit})['warnings']
                self.assertEqual(len(warnings), 1)
                self.assertIn(expected, warnings[0])
        warnings = audit.audit_pptx(self.path, style={'kind': 'concept', 'shape': 'ellipse'})['warnings']
        self.assertEqual(len(warnings), 1)
        self.assertIn('ellipse', warnings[0])

    def test_saved_audit_is_versioned_and_scoped(self):
        spec = {'kind': 'concept', 'shadow': 'none'}
        checks = {'allowed_inks': ['#aabbcc', '12F345'], 'forbidden_fonts': ['family0'],
                  'max_round_rect_ratio': 0.25}
        entry = {'visual': spec, 'details': {'audit': checks}}
        nodes = self.nodes.replace('prst="rect"', 'prst="roundRect"', 2)
        nodes = nodes.replace('<a:latin', '<a:solidFill><a:srgbClr val="AABBCC"/></a:solidFill><a:latin')
        nodes = nodes.replace('val="AABBCC"', 'val="765432"', 1)
        nodes = nodes.replace('</p:spPr>', '<a:effectLst><a:outerShdw/></a:effectLst></p:spPr>', 1)
        self.write_slide(nodes)
        with patch('figure_profiles.resolve', return_value=entry) as resolve:
            warnings = audit.audit_pptx(self.path, 'Sample@3')['warnings']
            resolve.assert_called_once_with('Sample@3', 'concept')
            self.assertEqual(len(warnings), 4)
            for text in ('Family0', '765432', 'roundRect', 'shadows'):
                self.assertIn(text, ' '.join(warnings))
            self.assertNotIn('AABBCC', ' '.join(warnings))
            self.assertEqual(len(audit.audit_pptx(self.path, spec)['warnings']), 1)
            self.assertFalse(audit.audit_pptx(self.path)['warnings'])
            self.assertEqual(resolve.call_count, 1)

    def test_round_rect_threshold_and_strict_prohibition(self):
        self.write_slide(self.nodes.replace('prst="rect"', 'prst="roundRect"', 4))
        for rules, expected in [({'max_round_rect_ratio': 1}, 0),
                                ({'max_round_rect_ratio': 0.75}, 1),
                                ({'max_round_rect_ratio': 0, 'forbid_all_round_rect': True}, 1)]:
            entry = {'visual': {'kind': 'concept', 'flow': 'vertical'}, 'details': {'audit': rules}}
            with patch('figure_profiles.resolve', return_value=entry):
                warnings = audit.audit_pptx(self.path, 2)['warnings']
                self.assertEqual(len(warnings), expected)
                if rules.get('forbid_all_round_rect'):
                    self.assertIn('none are allowed', warnings[0])

    def test_cli_limits_override_only_the_selected_fields(self):
        rules = {'max_base_tiers': 6, 'max_non_math_fonts': 1, 'min_stroke_pt': 0.3}
        entry = {'visual': {'kind': 'concept', 'flow': 'vertical'}, 'details': {'audit': rules}}
        report_path = self.path.with_suffix('.json')
        args = ['audit_pptx_style.py', str(self.path), '--style', 'Sample', '--min-stroke-pt', '0',
                '--max-non-math-fonts', '3', '--json', str(report_path), '--strict']
        with patch('figure_profiles.resolve', return_value=entry):
            with patch('sys.argv', args), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(audit.main(), 0)
            report = json.loads(report_path.read_text(encoding='utf-8'))
            self.assertEqual(len(report['warnings']), 1)
            self.assertIn('font sizes', report['warnings'][0])
            self.assertEqual(len(audit.audit_pptx(self.path, 'Sample')['warnings']), 3)

    def test_invalid_audit_settings(self):
        for rules in [{'allowed_inks': ['777']}, {'max_round_rect_ratio': -0.5},
                      {'forbid_all_round_rect': 'true'}, {'forbidden_fonts': 'Family'},
                      {'min_stroke_pt': float('nan')}, {'max_non_math_fonts': 2.5}]:
            entry = {'visual': {'kind': 'concept', 'flow': 'vertical'}, 'details': {'audit': rules}}
            with patch('figure_profiles.resolve', return_value=entry), self.assertRaises(ValueError):
                audit.audit_pptx(self.path, 'Sample')

    def test_pinned_library_revision_and_empty_library(self):
        home = self.path.parent / 'local'
        with patch.dict('os.environ', PAPER_WORKFLOW_HOME=str(home)):
            self.assertFalse(audit.audit_pptx(self.path)['warnings'])
            self.assertFalse(home.exists())
            spec = {'kind': 'concept', 'flow': 'horizontal'}
            checks = {'id': 'sample', 'audit': {'max_base_tiers': 6}}
            audit.figure_profiles.save(spec, 'Test', confirmed=True, details=checks)
            audit.figure_profiles.save(spec, 'Test', confirmed=True, revise=True, details={'id': 'sample'})
            self.assertEqual(len(audit.audit_pptx(self.path, 'sample@1')['warnings']), 1)
            self.assertFalse(audit.audit_pptx(self.path, '1')['warnings'])
            self.assertFalse(audit.audit_pptx(self.path, spec)['warnings'])
            with self.assertRaises(ValueError):
                audit.audit_pptx(self.path, 'Unknown')

    def test_resizing_and_possible_provenance_are_always_checked(self):
        for tag in ('normAutofit', 'spAutoFit'):
            with self.subTest(tag=tag):
                nodes = self.nodes.replace('Label', 'seed 1', 1)
                self.write_slide(nodes.replace('<a:bodyPr/>', f'<a:bodyPr><a:{tag}/></a:bodyPr>', 1))
                report = audit.audit_pptx(self.path)
                self.assertIn(tag, report['errors'][0])
                self.assertIn('seed 1', report['warnings'][0])


if __name__ == '__main__':
    unittest.main(verbosity=2)
