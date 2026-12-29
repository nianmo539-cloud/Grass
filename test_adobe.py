"""Source-only tests for Adobe designs. No Adobe process or JSX file is needed."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'engine'))
import adobe_tools as adobe

AE, PS = 'compose_ae', 'compose_ps'
TEXT = dict(text='标题\n第二行', x=30, y=90, size=48, color='#aB10fF')
RECT = dict(type='rect', x=20, y=30, width=301, height=125, color='#FF8000')


def design(*layers, **options):
    return dict(dict(name='测试', width=800, height=600, layers=list(layers)), **options)


def parse(kind, *layers, **options):
    return adobe.parse(kind, json.dumps(design(*layers, **options)))


class AdobeTests(unittest.TestCase):
    def render(self, kind, data):
        jsx = adobe.script(kind, data)
        self.assertTrue(jsx.isascii())
        self.assertEqual(json.loads(jsx.split('var d=', 1)[1].split(';\n', 1)[0]), data)
        self.assertEqual(jsx, adobe.script(kind, data))
        for forbidden in ('saveAs', '.save(', 'eval(', 'evalFile', 'doJavaScript', 'system.callSystem'):
            self.assertNotIn(forbidden, jsx)
        return jsx

    def reject(self, kind, *layers, **options):
        with self.subTest(kind=kind, layers=layers, options=options):
            with self.assertRaises(ValueError):
                parse(kind, *layers, **options)

    def test_legacy_payload_and_prompt(self):
        example, _ = json.JSONDecoder().raw_decode(adobe.PROMPT.split('Example: ')[1])
        for kind in (AE, PS):
            label, details, data = parse(kind, TEXT)
            self.assertIn(adobe.APPS[kind][1], label)
            self.assertIn(label, details)
            self.assertEqual(data, dict(name='测试', w=800, h=600, bg=[255]*3, duration=6, fps=30,
                                        layers=[dict(text='标题\r第二行', x=30, y=90, size=48,
                                                     rgb=[171, 16, 255], keys=[])]))
            self.render(kind, data)
            _, details, data = adobe.parse(kind, json.dumps(example))
            self.assertIn('文字 1，矩形 1', details)
            self.assertEqual([a.get('type', 'text') for a in data['layers']], ['rect', 'text'])
            self.render(kind, data)

    def test_editable_rectangles(self):
        for kind in (AE, PS):
            _, _, data = parse(kind, dict(RECT, opacity=0), TEXT, RECT, background='#112233')
            self.assertEqual(data['layers'][0]['rgb'], [255, 128, 0])
            self.assertEqual(data['layers'][0]['opacity'], 0)
            self.assertEqual(data['bg'], [17, 34, 51])
            jsx = self.render(kind, data)
            if kind == AE:
                for token in ('addShape()', 'ADBE Vector Shape - Rect', 'ADBE Vector Rect Size',
                              'ADBE Vector Fill Color', 'dx=a.width/2;dy=a.height/2', '[a.x+dx,a.y+dy]'):
                    self.assertIn(token, jsx)
                self.assertEqual(jsx.count('addSolid('), 1)  # background only
            else:
                for token in ('contentLayer', 'solidColorLayer', 'Rctn', 'a.x+a.width', 'a.y+a.height',
                              'DialogModes.NO', 'LayerKind.TEXT'):
                    self.assertIn(token, jsx)
                self.assertEqual(jsx.count('selection.fill('), 1)  # background only
                self.assertNotIn('rasterize', jsx)

    def test_ae_legacy_and_extended_animation(self):
        old = [[0, 0, 0, 0], [1.25, 30, 90, 100]]
        new = [[0, -800, -600, 100, 0, -3600], [2, 1600, 1200, 0, 125.5, 45.25]]
        _, _, data = parse(AE, dict(TEXT, keys=old, scale=75, rotation=-15.5),
                           dict(RECT, keys=new), duration=2, fps=60)
        self.assertEqual([a['keys'] for a in data['layers']], [old, new])
        self.assertEqual(data['layers'][0]['rotation'], -15.5)
        jsx = self.render(AE, data)
        for token in ('ADBE Scale', 'ADBE Rotate Z', '[a.scale,a.scale]', 'setValue(a.rotation)',
                      '[k[1]+dx,k[2]+dy]', 'setValueAtTime(k[0],k[3])', 'k.length===6',
                      'setValueAtTime(k[0],[k[4],k[4]])', 'setValueAtTime(k[0],k[5])'):
            self.assertIn(token, jsx)

    def test_ps_text_layout(self):
        layers = [dict(TEXT, type='text', align=a, leading=55, tracking=-25)
                  for a in ('left', 'center', 'right')]
        _, details, data = parse(PS, *layers)
        self.assertIn('"align": "right"', details)
        self.assertEqual([a['align'] for a in data['layers']], ['left', 'center', 'right'])
        self.assertEqual(data['layers'][0]['tracking'], -25)
        self.assertEqual(data['layers'][0]['leading'], 55)
        jsx = self.render(PS, data)
        for token in ('Justification.LEFT', 'Justification.CENTER', 'Justification.RIGHT',
                      't.tracking=a.tracking', 't.useAutoLeading=false', 't.leading=UnitValue(a.leading,"pt")'):
            self.assertIn(token, jsx)

    def test_reject_unknown_and_cross_app_fields(self):
        for kind in (AE, PS):
            self.reject(kind, TEXT, script='alert(1)')
            self.reject(kind, dict(TEXT, jsx='alert(1)'))
            self.reject(kind, dict(RECT, expression='value'))
            self.reject(kind, dict(RECT, text='extra'))
            self.reject(kind, dict(TEXT, width=100))
            self.reject(kind, dict(TEXT, type='image'))
            self.reject(kind, dict(TEXT, type=[]))
            self.reject(kind, dict(RECT, align='left'))
        for field in (dict(align='center'), dict(tracking=0), dict(leading=1)):
            self.reject(AE, dict(TEXT, **field))
            self.reject(PS, dict(RECT, **field))
        for field in (dict(scale=100), dict(rotation=0), dict(keys=[])):
            self.reject(PS, dict(TEXT, **field))
            self.reject(PS, dict(RECT, **field))
        self.reject(PS, TEXT, duration=6)
        self.reject(PS, TEXT, fps=30)
        self.reject('other', TEXT)

    def test_limits_and_types(self):
        for kind in (AE, PS):
            self.reject(kind)
            self.reject(kind, *([TEXT]*41))
            self.reject(kind, TEXT, width=7680, height=7680)
            self.reject(kind, TEXT, name='\u202eabc')
            self.reject(kind, dict(TEXT, text='\ud800'))
            self.reject(kind, dict(TEXT, text='A'*601))
            self.reject(kind, {k:v for k,v in RECT.items() if k != 'height'})
            for bad in (dict(width=0), dict(height=True), dict(width=1.2), dict(height=7681),
                        dict(color='#FFF'), dict(x=1601), dict(y=-601), dict(opacity=-1), dict(opacity=101)):
                self.reject(kind, dict(RECT, **bad))
        for bad in (dict(align='justify'), dict(align=[]), dict(tracking=False), dict(tracking=-1001),
                    dict(leading=0), dict(leading=1297), dict(leading='12')):
            self.reject(PS, dict(TEXT, **bad))
        for bad in (dict(scale=True), dict(scale=-1), dict(scale=1001), dict(rotation=-3601),
                    dict(rotation=float('nan')), dict(scale=float('inf'))):
            self.reject(AE, dict(RECT, **bad))
        self.reject(AE, TEXT, fps=61)
        self.reject(AE, TEXT, duration=0)

    def test_keyframe_limits(self):
        k = [0, 20, 30, 100]
        for rows in (None, {}, [k, k], [[1, 0, 0, 0], k], [k, [1, 20, 30, 100, 100, 0]], [k+[100]],
                     [[True, 1, 2, 3]], [[6.01, 1, 2, 3]], [[float('nan'), 1, 2, 3]],
                     [[0, 0, 0, 101]], [k+[False, 0]], [k+[100, 3601]], [k+[1001, 0]],
                     [k+[0, float('-inf')]], [[i/100, 0, 0, 100] for i in range(101)]):
            self.reject(AE, dict(RECT, keys=rows))

    def test_literals_are_not_code(self):
        text = '中文😀 ");alert(1);//\\\n#include "x"\u2028'
        for kind in (PS, AE):
            _, _, data = parse(kind, dict(TEXT, text=text), name=text)
            jsx = self.render(kind, data)
            self.assertNotIn('alert(1)', jsx)
            self.assertNotIn('#include', jsx)
            self.assertIn(r'\ud83d\ude00', jsx)
            for bad in ('alert(1)', json.dumps(design(TEXT))+' '*64000,
                        json.dumps(design(TEXT)).replace('"size":', '"size": 10, "size":')):
                with self.assertRaises(ValueError):
                    adobe.parse(kind, bad)

    def test_revalidate_before_dispatch(self):
        folder = MagicMock()
        with patch.object(adobe.subprocess, 'Popen') as popen:
            for bad in ({'"};alert(1);//': 1}, dict(rgb=[0, 0, 256]), dict(script='bad'), dict(width=0)):
                data = parse(PS, RECT)[2]
                data['layers'][0].update(bad)
                with self.assertRaises(ValueError):
                    adobe.launch(PS, Path('Photoshop.exe'), data, folder)
            with self.assertRaises(ValueError):
                adobe.script('unknown', parse(PS, TEXT)[2])
            folder.mkdir.assert_not_called()
            popen.assert_not_called()

    def test_executable_requires_expected_local_filename(self):
        with patch.object(adobe.winreg, 'OpenKey', side_effect=OSError), \
             patch.object(Path, 'is_file', return_value=True):
            for kind in (AE, PS):
                filename = adobe.APPS[kind][0]
                exe = Path('C:/Mock Adobe') / filename
                self.assertEqual(adobe.executable(kind, {kind: str(exe)}), exe)
                for bad in (filename, 'C:/Mock Adobe/other.exe', '//share/apps/' + filename):
                    with self.assertRaises(FileNotFoundError):
                        adobe.executable(kind, {kind: bad})

    def test_launch_is_mocked(self):
        for kind in (AE, PS):
            exe = Path('C:/Mock Adobe') / adobe.APPS[kind][0]
            data = parse(kind, RECT, TEXT)[2]
            with patch.object(adobe.tempfile, 'NamedTemporaryFile') as tmp, \
                 patch.object(adobe.subprocess, 'Popen') as popen:
                handle = tmp.return_value.__enter__.return_value
                handle.name = 'mock.jsx'
                adobe.launch(kind, exe, data, MagicMock())
                handle.write.assert_called_once_with(adobe.script(kind, data))
                popen.assert_called_once()
                self.assertEqual(popen.call_args.args[0], [str(exe)] + (['-r'] if kind == AE else []) + ['mock.jsx'])
                self.assertEqual(popen.call_args.kwargs['cwd'], exe.parent)


if __name__ == '__main__':
    unittest.main()
