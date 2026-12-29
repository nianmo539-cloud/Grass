"""Exercise the source writers only, in an isolated directory, without Office."""
import importlib.util
import json
import posixpath
import re
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent / 'engine'))
import office_tools as tools

PPT, XLS = 'create_pptx', 'create_xlsx'
DECK = {'name': '季度报告', 'title': '研发 & 设计 <2026>', 'subtitle': '上海 · 第四季度', 'slides': [
    {'title': '主要成果', 'bullets': ['交付率 95%', '满意度提升', '减少重复操作']},
    {'title': '展望', 'subtitle': '下个季度', 'bullets': ['让用户更早参与评审']},
    {'title': '项目进度', 'bullets': ['开发', '测试', '交付', '验收']},
]}
BOOK = {'name': '库存.XLSX', 'sheets': [
    {'name': '计划 & 实际', 'headers': ['品名', '数量', '已发', '备注', '单价'],
     'rows': [[' 茶叶 <A> ', 20, True, None, 12.5], ['咖啡', -1, False, '第一行\r\n第二行', 0]]},
    {'name': '输入', 'headers': ['文本'], 'rows': [['=1+2'], ['+SUM(A1)'], ['@test'], ['-1'], ['0012']]},
]}
CHART = {'title': '区域变化', 'subtitle': '环比',
         'theme': {'primary': '#172554', 'accent': '2563eb', 'highlight': '#AAEEFF', 'background': '#FAFAFF'},
         'slides': [{'title': '增减', 'subtitle': '较上月', 'chart': {
             'type': 'bar', 'labels': ['北 & 西', '东', '南'], 'values': [-2.5, 0, 5], 'unit': '万元'}},
                    {'title': '说明', 'bullets': ['确认订单', '回访客户']}]}
SUMMARY = {'headers': ['项目', '金额', '数量', '完成', '备注', '空列'], 'summary': True, 'freeze_columns': 1,
           'rows': [['=1+2', 0.1, 2, True, '3', None], ['茶', 0.2, -2, False, 4, None],
                    ['水', None, None, True, None, None]]}


class OfficeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / '模拟 桌面'
        self.folder.mkdir()

    def make(self, kind, obj):
        name, data, preview = tools.parse(kind, json.dumps(obj, ensure_ascii=False))
        self.assertIn(name, preview)
        path = tools.write(self.folder, kind, name, data)
        self.assertEqual(path.parent, self.folder)
        return path

    def test_prompt_examples_and_approval(self):
        examples = re.findall(r'^(create_\w+) (\{.*\})$', tools.PROMPT, re.M)
        self.assertEqual([k for k, _ in examples], [PPT, XLS])
        for kind, payload in examples:
            tools.parse(kind, payload)
        for kind, obj, expected in [(PPT, DECK, ['4 页', '主要成果', '让用户']),
                                    (XLS, BOOK, ['2 张', '2 行数据', '茶叶', '=1+2'])]:
            name, data, text = tools.parse(kind, json.dumps(obj))
            self.assertEqual(data, tools.parse(kind, json.dumps(obj, sort_keys=True))[1])
            hash((name, data))
            for s in expected:
                self.assertIn(s, text)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_reject_paths_even_at_write(self):
        for kind in (PPT, XLS):
            default, data, _ = tools.parse(kind, '{}')
            ext = default[-5:]
            for bad in ('', '.', '..', 'a.', ' a', 'a ', '../escape', '..\\x', '/tmp/a', 'C:x',
                        'C:\\x', '\\\\host\\share', 'file:stream', 'a*', 'q?', 'A\nB', 'x\x00',
                        'CON', 'nul.txt', 'Lpt2', 'COM¹.foo', 'aux .x', 'CONOUT$', 'a\u202eb',
                        'a\u2066b', '\ud800', '宽'*180, '😀'*91):
                with self.subTest(kind=kind, name=bad):
                    with self.assertRaises(ValueError):
                        tools.parse(kind, json.dumps({'name': bad + ext}))
                    with self.assertRaises(ValueError):
                        tools.write(self.folder, kind, bad + ext, data)
            for path in (Path('.'), self.folder/'..', self.root/'missing'):
                with self.assertRaises(ValueError):
                    tools.write(path, kind, default, data)
            with self.assertRaises(ValueError):
                tools.write(self.folder, kind, default, '{"path":"../file"}')
        self.assertEqual(list(self.root.iterdir()), [self.folder])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_invalid_payloads(self):
        with self.assertRaises(ValueError):
            tools.parse('create_docx', '{}')
        for kind in (XLS, PPT):
            for raw in (None, '', '[]', 'null', '{"name":"a","name":"b"}', '{} then run',
                        '{"macro":"x"}', '{"path":"C:"}', ' '*1000001):
                with self.assertRaises(ValueError):
                    tools.parse(kind, raw)
        for kind, bad in [(PPT, [{'slides': 'text'}, {'slides': [None]}, {'slides': [{}]},
                           {'slides': [{'title': 'A', 'bullets': 'not a list'}]},
                           {'slides': [{'title': 'A', 'bullets': ['a']*13}]},
                           {'slides': [{'title': 'A', 'url': 'file:///x'}]}, {'title': 'a'*57},
                           {'slides': [{'title': 'A'}]*51}, {'title': 'a\x00b'}, {'subtitle': 'x'}]),
                          (XLS, [{'sheet': 'a/b'}, {'sheet': "'test"}, {'sheet': 'a'*32},
                                 {'sheets': [{'name': 'X'}, {'name': 'x'}]}, {'sheets': []},
                                 {'sheets': [{}], 'rows': []}, {'rows': [[1]]}, {'headers': [1]},
                                 {'headers': ['a']*65}, {'headers': ['a'], 'rows': [[1, 2]]},
                                 {'headers': ['a']*10, 'rows': [[0]*10]*5000},
                                 *[{'headers': ['a'], 'rows': [[v]]} for v in
                                   [float('nan'), float('inf'), 10**20, {'formula': '=1'}, [], '\uffff']]])]:
            for obj in bad:
                with self.assertRaises(ValueError, msg=str(obj)[:100]):
                    tools.parse(kind, json.dumps(obj))

    def test_no_overwrite_and_cleanup(self):
        for kind in (PPT, XLS):
            name, data, _ = tools.parse(kind, '{}')
            original = self.folder / name
            original.write_bytes(b'original')
            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(lambda _: tools.write(self.folder, kind, name, data), range(3)))
            self.assertEqual({p.name for p in results}, {f'{name[:-5]} ({i}){name[-5:]}' for i in (2, 3, 4)})
            self.assertEqual(original.read_bytes(), b'original')
            before = set(self.folder.iterdir())
            with patch.object(ZipFile, 'testzip', return_value='bad part'), self.assertRaises(OSError):
                tools.write(self.folder, kind, name, data)
            self.assertEqual(set(self.folder.iterdir()), before)
        self.assertFalse(list(self.folder.glob('.grass-*')))

    def test_invalid_content_type_never_published(self):
        original = tools._Package.pack

        def bad_mime(package):
            for item in package.types:
                if 'PartName' in item.attrib:
                    item.set('ContentType', item.get('ContentType').replace('+xml', '.xml'))
            return original(package)

        with patch.object(tools._Package, 'pack', bad_mime):
            for kind in (PPT, XLS):
                with self.assertRaisesRegex(OSError, 'content types'):
                    self.make(kind, {})
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_packages_are_self_contained(self):
        for kind, obj in ((PPT, DECK), (XLS, BOOK)):
            with ZipFile(self.make(kind, obj)) as z:
                self.assertIsNone(z.testzip())
                names = set(z.namelist())
                for path in names:
                    self.assertNotRegex(path.lower(), r'(^/|\.\.|vba|external|activex|embeddings|\.bin)')
                    root = ET.fromstring(z.read(path))
                    self.assertIsNone(root.find('.//{*}f'))
                    self.assertIsNone(root.find('.//{*}hyperlink'))
                    if path.endswith('.rels'):
                        base = posixpath.dirname(posixpath.dirname(path))
                        for rel in root:
                            self.assertNotIn('TargetMode', rel.attrib)
                            target = posixpath.normpath(posixpath.join(base, rel.get('Target')))
                            self.assertIn(target, names)
                self.assertNotIn(b'macroEnabled', z.read('[Content_Types].xml'))
                if kind == PPT:
                    root = ET.fromstring(z.read('ppt/slides/slide2.xml'))
                    self.assertIn('满意度提升', [t.text for t in root.findall('.//{*}t')])
                else:
                    root = ET.fromstring(z.read('xl/worksheets/sheet2.xml'))
                    self.assertTrue(all(c.get('t') == 'inlineStr' for c in root.findall('.//{*}c')))
                    self.assertEqual(root.find('{*}autoFilter').get('ref'), 'A1:A6')

    def test_adaptive_pagination(self):
        points = [f'{i:02}' + '中文'*74 for i in range(12)]
        deck = {'slides': [{'title': '项目'*28, 'subtitle': '议题'*45, 'bullets': points}]}
        with ZipFile(self.make(PPT, deck)) as z:
            slides = [p for p in z.namelist() if re.fullmatch('ppt/slides/slide[0-9]+.xml', p)]
            self.assertGreater(len(slides), 1)
            texts = []
            for p in slides:
                root = ET.fromstring(z.read(p))
                texts.extend(t.text for t in root.findall('.//{*}t') if t.text in points)
                for xfrm in root.findall('.//{*}xfrm'):
                    off, ext = xfrm
                    for axis, bound in [('x', 12192000), ('y', 6858000)]:
                        self.assertGreaterEqual(int(off.get(axis)), 0)
                        self.assertLessEqual(int(off.get(axis)) + int(ext.get('c'+axis)), bound)
            self.assertEqual(texts, points)

    def test_wide_table_and_literal_strings(self):
        obj = {'headers': ['列']*28, 'rows': [['_x000A_']*27 + ['<f>1+1</f>']]}
        with ZipFile(self.make(XLS, obj)) as z:
            root = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
            self.assertEqual(root.find('{*}dimension').get('ref'), 'A1:AB2')
            self.assertEqual(root.find('.//{*}c[@r="A2"]/{*}is/{*}t').text, '_x005F_x000A_')
            self.assertEqual(root.find('.//{*}c[@r="AB2"]/{*}is/{*}t').text, '<f>1+1</f>')

    def test_editable_chart_and_theme(self):
        _, data, preview = tools.parse(PPT, json.dumps(CHART))
        self.assertEqual(json.loads(data), CHART)
        for text in ('3 页', '#2563EB', '条形图', '北 & 西 -2.5万元', '东 0万元'):
            self.assertIn(text, preview)
        with ZipFile(self.make(PPT, CHART)) as z:
            self.assertFalse(any(re.search('media|embeddings|vba|charts/', p) for p in z.namelist()))
            theme = ET.fromstring(z.read('ppt/theme/theme1.xml'))
            for key, value in [('dk1', '172554'), ('lt2', 'FAFAFF'), ('accent1', '2563EB'), ('accent2', 'AAEEFF')]:
                self.assertEqual(theme.find(f'.//{{*}}{key}/{{*}}srgbClr').get('val'), value)
            for page, color in [(1, '172554'), (2, 'FAFAFF'), (3, 'FAFAFF')]:
                root = ET.fromstring(z.read(f'ppt/slides/slide{page}.xml'))
                self.assertEqual(root.find('.//{*}bg//{*}srgbClr').get('val'), color)
            self.assertIn('2563EB', [c.get('val') for c in root.findall('.//{*}srgbClr')])
            chart = ET.fromstring(z.read('ppt/slides/slide2.xml'))
            shapes = {s.find('.//{*}cNvPr').get('name'): s for s in chart.findall('.//{*}sp')}
            self.assertEqual(shapes['类别 1'].find('.//{*}t').text, '北 & 西')
            self.assertEqual(shapes['数值 2'].find('.//{*}t').text, '0万元')
            self.assertEqual(shapes['零值 2'].find('.//{*}prstGeom').get('prst'), 'ellipse')
            neg, pos = shapes['数据条 1'], shapes['数据条 3']
            self.assertEqual(neg.find('.//{*}prstGeom').get('prst'), 'rect')
            self.assertEqual(pos.find('.//{*}srgbClr').get('val'), '2563EB')
            left = int(neg.find('.//{*}off').get('x'))
            width = int(neg.find('.//{*}ext').get('cx'))
            self.assertAlmostEqual(left + width, int(pos.find('.//{*}off').get('x')), delta=1)
            self.assertAlmostEqual(2 * width, int(pos.find('.//{*}ext').get('cx')), delta=1)
        # Request-local palette: a custom deck must not recolor the next one.
        with ZipFile(self.make(PPT, DECK)) as z:
            theme = ET.fromstring(z.read('ppt/theme/theme1.xml'))
            self.assertEqual(theme.find('.//{*}accent1/{*}srgbClr').get('val'), '007B70')

    def test_chart_extremes_fit_slide(self):
        for values in ([0]*8, [-5], [9.9e307, -9.9e307, 2.3e-308], [1, 4, 9]):
            chart = {'values': values, 'labels': ['地区'*6]*len(values), 'unit': '百万美元每月'}
            obj = {'slides': [{'title': '范围', 'subtitle': '八项', 'chart': chart}]}
            with ZipFile(self.make(PPT, obj)) as z:
                root = ET.fromstring(z.read('ppt/slides/slide1.xml'))
                ids = [e.get('id') for e in root.findall('.//{*}cNvPr')]
                self.assertEqual(len(ids), len(set(ids)))
                for off, ext in root.findall('.//{*}xfrm'):
                    for axis, bound in [('x', 12192000), ('y', 6858000)]:
                        self.assertGreater(int(ext.get('c'+axis)), 0)
                        self.assertGreaterEqual(int(off.get(axis)), 0)
                        self.assertLessEqual(int(off.get(axis)) + int(ext.get('c'+axis)), bound)

    def test_static_summary_and_filter_boundaries(self):
        _, data, preview = tools.parse(XLS, json.dumps(SUMMARY))
        self.assertEqual(json.loads(data), SUMMARY)
        self.assertIn('3 行数据', preview)
        self.assertIn('静态合计：金额：0.3 | 数量：0', preview)
        self.assertIn('冻结 1 行、1 列', preview)
        with ZipFile(self.make(XLS, SUMMARY)) as z:
            root = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
            self.assertIsNone(root.find('.//{*}f'))
            self.assertEqual(root.find('{*}dimension').get('ref'), 'A1:F5')
            self.assertEqual(root.find('{*}autoFilter').get('ref'), 'A1:F4')
            self.assertEqual(root.find('.//{*}pane').get('topLeftCell'), 'B2')
            self.assertEqual(root.find('.//{*}c[@r="A2"]').get('t'), 'inlineStr')
            totals = root.findall('.//{*}row')[-1]
            self.assertEqual([''.join(c.itertext()) for c in totals], ['合计', '0.3', '0', '', '', ''])
            self.assertEqual(totals[1].get('t', 'n'), 'n')
            self.assertEqual(len({c.get('s') for c in totals}), 1)

    def test_sheet_specific_options(self):
        base = {'headers': ['金额', '编号'], 'rows': [[-0.2, 1], [0.3, 2]]}
        obj = {'sheets': [dict(base, summary=['金额'], freeze=False, filter=False),
                          dict(base, summary=True, freeze=False, freeze_columns=1), base]}
        with ZipFile(self.make(XLS, obj)) as z:
            one, two, three = [ET.fromstring(z.read(f'xl/worksheets/sheet{i}.xml')) for i in (1, 2, 3)]
            self.assertIsNone(one.find('.//{*}pane'))
            self.assertIsNone(one.find('{*}autoFilter'))
            self.assertEqual(one.find('.//{*}c[@r="A4"]/{*}v').text, '0.1')
            self.assertIsNone(one.find('.//{*}c[@r="B4"]/{*}v'))
            self.assertEqual(two.find('.//{*}c[@r="B4"]/{*}v').text, '3')
            self.assertEqual(two.find('.//{*}pane').get('topLeftCell'), 'B1')
            self.assertEqual(two.find('.//{*}pane').get('activePane'), 'topRight')
            self.assertEqual(three.find('.//{*}pane').get('topLeftCell'), 'A2')
            self.assertEqual(three.find('{*}autoFilter').get('ref'), 'A1:B3')
            self.assertEqual(len(three.findall('.//{*}row')), 3)

    def test_decimal_summary_cancellation_and_large_values(self):
        obj = {'headers': ['金额', '规模'], 'summary': True,
               'rows': [[9e307, 2e100], [0.01, 1e100], [-9e307, None]]}
        with ZipFile(self.make(XLS, obj)) as z:
            root = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
            self.assertEqual(root.find('.//{*}c[@r="A5"]/{*}v').text, '0.01')
            self.assertEqual(float(root.find('.//{*}c[@r="B5"]/{*}v').text), 3e100)

    def test_bad_chart_or_formula_never_published(self):
        original = tools._Package.pack

        def corrupt(package):
            if 'ppt/presentation.xml' in package.parts:
                slide = package.parts['ppt/slides/slide2.xml']
                for t in slide.iter('a:t'):
                    if t.text == '5万元':
                        t.text = '0万元'
            else:
                sheet = package.parts['xl/worksheets/sheet1.xml']
                ET.SubElement(sheet.find('.//c[@r="B5"]'), 'f').text = '1+2'
            return original(package)

        with patch.object(tools._Package, 'pack', corrupt):
            for kind, obj in [(PPT, CHART), (XLS, SUMMARY)]:
                with self.assertRaises(OSError):
                    self.make(kind, obj)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_reject_unsafe_or_invalid_options_at_parse_and_write(self):
        chart = {'labels': ['A'], 'values': [1]}
        bad_charts = [None, [], {}, dict(chart, labels=[]), dict(chart, labels=['长'*13]),
                      dict(chart, labels=['X', 'Y']), dict(chart, labels=['X']*9, values=[1]*9),
                      dict(chart, type='script'), dict(chart, macro='x'), dict(chart, unit='x'*7),
                      *[dict(chart, values=[v]) for v in [None, True, '=1', float('inf'), float('nan'),
                                                         10**18, {'formula': 'A2'}]]]
        bad_decks = [{'slides': [{'title': 'X', 'chart': c}]} for c in bad_charts]
        bad_decks.append({'slides': [{'title': 'X', 'chart': chart, 'bullets': ['Y']}]})
        bad_decks.extend({'theme': t} for t in [None, 'red', {'script': 'x'}, {'accent': 42},
                                                {'primary': '#abc'}, {'background': '#000000"/>'}])
        bad_books = [dict(SUMMARY, summary=v) for v in [None, 1, 0, [], 'SUM(A1)', {'formula': 'x'},
                                                       ['金额', '金额'], ['不存在'], ['完成'], ['空列'], ['备注']]]
        bad_books.extend(dict(SUMMARY, **opt) for opt in [dict(freeze=1), dict(filter='yes'),
                         dict(freeze_columns=True), dict(freeze_columns=-1), dict(freeze_columns=6)])
        bad_books.extend([{'headers': ['列'], 'rows': rows, 'summary': True} for rows in
                          [[], [[True]], [[None]], [['=2']], [[9e307], [9e307]]]])
        bad_books.append({'headers': ['a', 'a'], 'rows': [[1, 2]], 'summary': ['a']})
        bad_books.append({'headers': ['a']*10, 'rows': [[1]*10]*4999, 'summary': True})
        for kind, cases in [(PPT, bad_decks), (XLS, bad_books)]:
            name, _, _ = tools.parse(kind, '{}')
            for obj in cases:
                raw = json.dumps(obj)
                with self.subTest(kind=kind, payload=raw[:120]):
                    with self.assertRaises(ValueError):
                        tools.parse(kind, raw)
                    with self.assertRaises(ValueError):
                        tools.write(self.folder, kind, name, raw)
        self.assertEqual(list(self.folder.iterdir()), [])

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'optional python-pptx not installed')
    def test_chart_reader(self):
        from pptx import Presentation
        deck = Presentation(self.make(PPT, CHART))
        shapes = {s.name: s for s in deck.slides[1].shapes}
        self.assertEqual(str(shapes['数据条 3'].fill.fore_color.rgb), '2563EB')
        self.assertEqual(shapes['数值 1'].text, '-2.5万元')
        shapes['数值 1'].text = '新值'
        shapes['数据条 1'].width = shapes['数据条 3'].width
        self.assertEqual(shapes['数值 1'].text, '新值')
        self.assertEqual(shapes['数据条 1'].width, shapes['数据条 3'].width)

    @unittest.skipUnless(importlib.util.find_spec('openpyxl'), 'optional openpyxl not installed')
    def test_summary_reader(self):
        from openpyxl import load_workbook
        book = load_workbook(self.make(XLS, SUMMARY), data_only=False)
        self.addCleanup(book.close)
        sheet = book.active
        self.assertEqual(sheet.freeze_panes, 'B2')
        self.assertEqual(sheet.auto_filter.ref, 'A1:F4')
        self.assertEqual(tuple(sheet.values)[-1], ('合计', 0.3, 0, None, None, None))
        self.assertTrue(sheet['B5'].font.bold)
        self.assertEqual(sheet['A2'].data_type, 's')
        self.assertFalse(any(c.data_type == 'f' for row in sheet for c in row))

    @unittest.skipUnless(importlib.util.find_spec('pptx'), 'optional python-pptx not installed')
    def test_python_pptx(self):
        from pptx import Presentation
        prs = Presentation(self.make(PPT, DECK))
        self.assertEqual(len(prs.slides), 4)
        self.assertEqual(prs.slide_width*9, prs.slide_height*16)
        self.assertEqual(len(prs.slide_masters), 1)
        for i, slide in enumerate(prs.slides):
            self.assertEqual(slide.slide_layout.slide_master.part, prs.slide_master.part)
            self.assertEqual(len(set(s.shape_id for s in slide.shapes)), len(slide.shapes))
            texts = [s.text for s in slide.shapes if s.has_text_frame]
            spec = DECK['slides'][i-1] if i else DECK
            for text in [spec['title'], *spec.get('bullets', [])]:
                self.assertIn(text, texts)
        self.assertEqual(len(Presentation(self.make(PPT, {})).slides), 1)

    @unittest.skipUnless(importlib.util.find_spec('openpyxl'), 'optional openpyxl not installed')
    def test_openpyxl(self):
        from openpyxl import load_workbook
        book = load_workbook(self.make(XLS, BOOK), data_only=False)
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames, ['计划 & 实际', '输入'])
        sheet = book.active
        self.assertEqual(sheet.freeze_panes, 'A2')
        self.assertEqual(sheet.auto_filter.ref, 'A1:E3')
        self.assertTrue(sheet['A1'].font.bold)
        self.assertNotEqual(sheet['B2'].fill.fgColor.rgb, sheet['B3'].fill.fgColor.rgb)
        self.assertEqual(tuple(sheet.values)[1], (' 茶叶 <A> ', 20, True, None, 12.5))
        self.assertEqual(sheet['D3'].value, '第一行\n第二行')
        self.assertGreater(sheet.row_dimensions[3].height, sheet.row_dimensions[2].height)
        for cell, row in zip(book['输入']['A'][1:], BOOK['sheets'][1]['rows']):
            self.assertEqual((cell.data_type, cell.value, cell.hyperlink), ('s', row[0], None))
        empty = load_workbook(self.make(XLS, {}))
        self.addCleanup(empty.close)
        self.assertEqual(empty.sheetnames, ['工作表1'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
