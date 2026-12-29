"""Grass native Office writers. The caller owns approval and desktop discovery."""
from __future__ import annotations

import io
import json
import math
import os
import re
import tempfile
import unicodedata
from decimal import Decimal, localcontext
from pathlib import Path, PureWindowsPath
from typing import NamedTuple
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

PROMPT = '''For a new editable PowerPoint or Excel file on Desktop use exactly one of these
native actions followed by a single JSON object, never shell commands, scripts or Office automation.
create_pptx {"name":"季度复盘.pptx","title":"季度复盘","theme":{"primary":"#172554","accent":"#2563EB"},"slides":[{"title":"交付进展","bullets":["上线新版搜索","完成移动端适配"]},{"title":"季度交付量","chart":{"type":"bar","labels":["一季度","二季度"],"values":[12,18],"unit":"项"}}]}
Top-level title adds a cover. Each slide needs a title (up to 56 characters); subtitle
(up to 90) and bullets (up to 12 strings of 150 characters each) are optional. Use short,
concrete points in the user's language. Layout and page breaks are automatic. Max 50 slides of input.
Optional theme keys: primary (cover/ink), accent, highlight, background, each #RRGGBB.
Instead of bullets, use chart for editable horizontal bars: type bar only, 1-8 matching short
labels (up to 12 Chinese or 24 ASCII characters) and numbers, optional unit (up to 6 characters).
create_xlsx {"name":"库存.xlsx","sheet":"库存","headers":["品名","数量","在库"],"rows":[["纸张",20,true],["墨盒",0,false]],"summary":["数量"],"freeze_columns":1}
For multiple sheets use {"name":"台账","sheets":[{"name":"一月","headers":["项目","金额"],"rows":[["材料",1200]]}]}.
Use 1-12 sheets, 1-64 text headers, up to 5000 equal-width rows per sheet, 50000 cells total.
Cells are literal strings, numbers, booleans or null. Use strings for IDs and long numbers.
Per sheet: freeze (header) and filter default to true; freeze_columns defaults to 0 (leave a column unfrozen).
Optional summary: true sums all numeric columns, or list unique numeric header names to sum.
Null cells are ignored; totals are static numbers below the filter, not formulas.
Filename is optional and must be a plain filename, never a path. Use {} for a blank file.
Do not include macros, formulas, links, extra fields or commentary. Wait for approval and verified success.'''

_DEFAULTS = {'create_pptx': '新建演示文稿.pptx', 'create_xlsx': '新建工作簿.xlsx'}
_BAD_TEXT = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff\ufffe\uffff]')


def _text(value, limit, *, empty=False):
    if (not isinstance(value, str) or len(value) > limit or _BAD_TEXT.search(value)
            or (not empty and not value.strip())):
        raise ValueError('Invalid Office text')
    return value.replace('\r\n', '\n').replace('\r', '\n')


def _filename(kind, name):
    if kind not in _DEFAULTS:
        raise ValueError('Unknown Office action')
    ext = _DEFAULTS[kind][-5:]
    name = _text(name, 180)
    if not name.casefold().endswith(ext):
        name += ext
    stem = name[:-5]
    if (not stem or stem != stem.strip().strip('.') or len(name.encode('utf-16-le')) > 360
            or PureWindowsPath(name).name != name or re.search(r'[<>:"/\\|?*\t\n]', name)
            or any(unicodedata.category(c) == 'Cf' for c in name)
            or re.fullmatch(r'(?i:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])',
                            stem.split('.')[0].rstrip())):
        raise ValueError('Invalid Office filename')
    return name


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Repeated JSON field')
    return obj


def _object(payload):
    if not isinstance(payload, str) or len(payload) > 1_000_000:
        raise ValueError('Invalid Office payload')
    try:
        obj = json.loads(payload, object_pairs_hook=_unique)
    except RecursionError as e:
        raise ValueError('JSON too deeply nested') from e
    if not isinstance(obj, dict):
        raise ValueError('Expected a JSON object')
    return obj


def _width(text):
    # Approximate display width in half-em units, counting wide CJK glyphs twice.
    return sum(4 if c == '\t' else 2 if unicodedata.east_asian_width(c) in 'WFA' else 1
               for c in text)


def _lines(text, width):
    return sum(max(1, math.ceil(_width(line) / width)) for line in text.split('\n'))


def _phrase(value, limit):
    return ' '.join(_text(value, limit).split())


class _Page(NamedTuple):
    title: str
    sub: str
    points: list[str]
    start: int
    bars: tuple[tuple[str, int | float, str], ...] = ()


def _bars(chart):
    if (not isinstance(chart, dict) or set(chart) - {'type', 'labels', 'values', 'unit'}
            or chart.get('type', 'bar') != 'bar'):
        raise ValueError('Invalid chart fields')
    labels, values = chart.get('labels'), chart.get('values')
    if (not isinstance(labels, list) or not isinstance(values, list)
            or not 1 <= len(labels) <= 8 or len(labels) != len(values)):
        raise ValueError('Expected 1-8 chart label/value pairs')
    unit = _phrase(chart['unit'], 6) if 'unit' in chart else ''
    bars = []
    for label, value in zip(labels, values):
        label = _phrase(label, 24)
        if _width(label) > 24 or type(value) not in (int, float):
            raise ValueError('Invalid chart label or value')
        bars.append((label, _cell(value), str(value) + unit))
    return tuple(bars)


def _slides(obj):
    if set(obj) - {'title', 'subtitle', 'slides', 'theme'} or ('subtitle' in obj and 'title' not in obj):
        raise ValueError('Invalid presentation fields')
    colors = _palette(obj.get('theme', {}))
    slides = obj.get('slides', [])
    if not isinstance(slides, list) or len(slides) > 50:
        raise ValueError('Invalid slide list')
    if 'title' in obj:
        slides = [{k: obj[k] for k in ('title', 'subtitle') if k in obj}] + slides
    pages = []
    for slide in slides:
        if not isinstance(slide, dict) or set(slide) - {'title', 'subtitle', 'bullets', 'chart'}:
            raise ValueError('Invalid slide fields')
        title = _phrase(slide.get('title'), 56)
        sub = _phrase(slide['subtitle'], 90) if 'subtitle' in slide else ''
        bullets = slide.get('bullets', [])
        if not isinstance(bullets, list) or len(bullets) > 12:
            raise ValueError('Invalid bullet list')
        if 'chart' in slide:
            if bullets:
                raise ValueError('Use a separate slide for chart and bullets')
            pages.append(_Page(title, sub, [], 1, _bars(slide['chart'])))
            continue
        # Reserve enough vertical space at 18 pt; never truncate or drop a point.
        group, used, start = [], 0, 1
        for value in bullets:
            point = _phrase(value, 150)
            height = _row_height(point)
            if group and (used + height > (272 if sub else 324) or len(group) == 5):
                pages.append(_Page(title, sub, group, start))
                start += len(group)
                group, used = [], 0
            group.append(point)
            used += height
        pages.append(_Page(title, sub, group, start))
    return colors, pages or [_Page('', '', [], 1)]


def _row_height(point):
    return 24 + 26 * _lines(point, 70)


def _cell(value):
    if isinstance(value, str):
        return _text(value, 2000, empty=True)
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int) and abs(value) < 10**15:
        return value
    if isinstance(value, float) and (value == 0 or 2.225074e-308 <= abs(value) < 1e308):
        return value
    raise ValueError('Invalid cell; use text for long numbers')


class _Sheet(NamedTuple):
    name: str
    table: list
    has_summary: bool
    freeze: bool
    freeze_columns: int
    filter: bool

    @property
    def data_end(self):
        return len(self.table) - self.has_summary  # Includes the header, never the totals.


def _totals(table, option):
    if len(table) < 2:
        raise ValueError('Summary requires data')
    headers = table[0]
    if option is not True:
        if not isinstance(option, list) or not 1 <= len(option) <= len(headers):
            raise ValueError('Expected summary column names')
        option = [_text(h, 120) for h in option]
        if len(set(option)) != len(option) or any(headers.count(h) != 1 for h in option):
            raise ValueError('Unknown or ambiguous summary column')
    totals = [None] * len(headers)
    for j, header in enumerate(headers):
        if option is not True and header not in option:
            continue
        values = [row[j] for row in table[1:] if row[j] is not None]
        if not values or any(type(v) not in (int, float) for v in values):
            if option is True:
                continue
            raise ValueError('Summary requires numeric columns')
        if all(type(v) is int for v in values):
            totals[j] = _cell(sum(values))
            continue
        # Sum the decimal literals written to the sheet, not their binary approximations.
        # Enough digits for the full _cell exponent range and up to 5000 addends.
        with localcontext() as ctx:
            ctx.prec = 650
            total = sum(Decimal(str(v)) for v in values)
        number = float(total)
        if total and not number:
            raise ValueError('Summary underflow')
        totals[j] = _cell(number)
    if all(v is None for v in totals):
        raise ValueError('No numeric columns to summarize')
    if totals[0] is None:
        totals[0] = '合计'
    return totals


def _sheets(obj):
    fields = {'headers', 'rows', 'summary', 'freeze', 'freeze_columns', 'filter'}
    if 'sheets' in obj:
        items = obj['sheets']
        if len(obj) != 1 or not isinstance(items, list) or not 1 <= len(items) <= 12:
            raise ValueError('Invalid sheet list')
    else:
        if set(obj) - (fields | {'sheet'}):
            raise ValueError('Invalid workbook fields')
        items = [dict(obj)]
        items[0]['name'] = items[0].pop('sheet', '工作表1')
    sheets, names, count = [], set(), 0
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict) or set(item) - (fields | {'name'}):
            raise ValueError('Invalid sheet fields')
        name = _text(item.get('name', f'工作表{i}'), 31)
        if (name != name.strip().strip("'") or len(name.encode('utf-16-le')) > 62
                or re.search(r'[\[\]:*?/\\\n\t]', name) or name.casefold() in names | {'history'}):
            raise ValueError('Invalid or duplicate sheet name')
        names.add(name.casefold())
        headers, rows = item.get('headers', []), item.get('rows', [])
        if (not isinstance(headers, list) or not isinstance(rows, list) or len(headers) > 64
                or len(rows) > 5000 or (not headers and (rows or 'headers' in item))):
            raise ValueError('Invalid table size')
        freeze, columns = item.get('freeze', True), item.get('freeze_columns', 0)
        filtering, summary = item.get('filter', True), item.get('summary', False)
        if (type(freeze) is not bool or type(filtering) is not bool or type(columns) is not int
                or not 0 <= columns <= max(0, len(headers) - 1)):
            raise ValueError('Invalid freeze or filter options')
        count += (1 + len(rows) + (summary is not False)) * len(headers)
        if count > 50000:
            raise ValueError('Too many cells')
        table = [[_text(h, 120) for h in headers]] if headers else []
        for row in rows:
            if not isinstance(row, list) or len(row) != len(headers):
                raise ValueError('Row width does not match headers')
            table.append([_cell(v) for v in row])
        if summary is not False:
            table.append(_totals(table, summary))
        sheets.append(_Sheet(name, table, summary is not False, freeze, columns, filtering))
    return sheets


def _validate(kind, obj):
    return _slides(obj) if kind == 'create_pptx' else _sheets(obj)


def parse(kind: str, payload: str) -> tuple[str, str, str]:
    """No I/O. Return an immutable, hashable payload for approval and replay checks."""
    if kind not in _DEFAULTS:
        raise ValueError('Unknown Office action')
    obj = _object(payload)
    name = _filename(kind, obj.pop('name', _DEFAULTS[kind]))
    content = _validate(kind, obj)
    preview = [f'在桌面新建：{name}', '同名文件自动编号，不覆盖原件。']
    if kind == 'create_pptx':
        colors, pages = content
        preview.append(f'PowerPoint · 共 {len(pages)} 页')
        if obj.get('theme'):
            preview.append('配色：' + ' · '.join(f'{key} #{colors[slot]}' for key, slot in _THEME_KEYS.items()))
        for i, (title, sub, points, _, bars) in enumerate(pages, 1):
            preview.append(f'{i}. {title or "空白页"}' + (f' · {sub}' if sub else ''))
            preview.extend('  • ' + point for point in points)
            if bars:
                preview.append('  条形图：' + ' · '.join(f'{label} {text}' for label, _, text in bars))
    else:
        preview.append(f'Excel · 共 {len(content)} 张工作表')
        for sheet in content:
            table, end = sheet.table, sheet.data_end
            if not table:
                preview.append(f'{sheet.name}：空白表')
                continue
            preview.append(f'{sheet.name}：{end-1} 行数据 × {len(table[0])} 列')
            if not sheet.freeze or sheet.freeze_columns or not sheet.filter:
                preview.append(f'冻结 {int(sheet.freeze)} 行、{sheet.freeze_columns} 列 · 筛选：{"开" if sheet.filter else "关"}')
            if sheet.has_summary:
                preview.append('静态合计：' + ' | '.join(f'{h}：{v}' for h, v in zip(table[0], table[-1])
                                                      if type(v) in (int, float)))
            for row in table[:min(6, end)]:
                preview.append(' | '.join('' if v is None else str(v) for v in row))
            if end > 6:
                preview.append(f'… 另有 {end-6} 行')
    details = '\n'.join(preview)
    if len(details) > 3200:
        details = details[:3200] + '…（仅预览部分内容）'
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return name, data, details


# Only fixed package paths and internal relationships are emitted. User text is
# always serialized by ElementTree, never interpolated into markup or a target.
_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_X = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
_A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
_MIME = 'application/vnd.openxmlformats-officedocument.'
_INK, _TEAL, _MINT, _PAPER, _GRAY = '103639', '007B70', '83E2BC', 'F6F8F4', '506B70'


def _add(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})


class _Package:
    def __init__(self, main):
        self.parts = {}
        self.types = ET.Element('Types', xmlns='http://schemas.openxmlformats.org/package/2006/content-types')
        _add(self.types, 'Default', Extension='rels', ContentType='application/vnd.openxmlformats-package.relationships+xml')
        _add(self.types, 'Default', Extension='xml', ContentType='application/xml')
        self.rels('_rels/.rels', [('officeDocument', main)])

    def part(self, path, root, mime):
        self.parts[path] = root
        _add(self.types, 'Override', PartName='/' + path, ContentType=_MIME + mime + '+xml')

    def rels(self, path, links):
        root = ET.Element('Relationships', xmlns='http://schemas.openxmlformats.org/package/2006/relationships')
        for i, (kind, target) in enumerate(links, 1):
            _add(root, 'Relationship', Id=f'rId{i}', Type=_R + '/' + kind, Target=target)
        self.parts[path] = root

    def pack(self):
        self.parts['[Content_Types].xml'] = self.types
        buf = io.BytesIO()
        with ZipFile(buf, 'w', compression=ZIP_DEFLATED) as z:
            for path, root in self.parts.items():
                z.writestr(path, ET.tostring(root, encoding='utf-8', xml_declaration=True))
        return buf.getvalue()


# SpreadsheetML ---------------------------------------------------------------
def _styles():
    root = ET.Element('styleSheet', xmlns=_X)
    fonts = _add(root, 'fonts', count=3)
    for color, bold in [(_INK, False), ('FFFFFF', True), (_TEAL, True)]:
        font = _add(fonts, 'font')
        _add(font, 'name', val='Microsoft YaHei')
        if bold:
            _add(font, 'b')
        _add(font, 'color', rgb='FF' + color)
        _add(font, 'sz', val=11)
    fills = _add(root, 'fills', count=6)
    for pattern in ('none', 'gray125'):
        _add(_add(fills, 'fill'), 'patternFill', patternType=pattern)
    for color in (_INK, 'FFFFFF', 'EAF5F1', 'CCEEE3'):
        fill = _add(_add(fills, 'fill'), 'patternFill', patternType='solid')
        _add(fill, 'fgColor', rgb='FF' + color)
        _add(fill, 'bgColor', indexed=64)
    _add(_add(root, 'borders', count=1), 'border')
    _add(_add(root, 'cellStyleXfs', count=1), 'xf', numFmtId=0, fontId=0, fillId=0, borderId=0)
    xfs = _add(root, 'cellXfs', count=7)
    for font, fill in ((0, 0), (1, 2), (0, 3), (2, 3), (0, 4), (2, 4), (2, 5)):
        xf = _add(xfs, 'xf', numFmtId=0, fontId=font, fillId=fill, borderId=0,
                  xfId=0, applyFill=1, applyFont=1, applyAlignment=1)
        _add(xf, 'alignment', vertical='center', horizontal='left' if font == 1 else 'general', wrapText=1)
    _add(_add(root, 'cellStyles', count=1), 'cellStyle', name='Normal', xfId=0, builtinId=0)
    return root


def _col(n):
    result = ''
    while n:
        n, digit = divmod(n - 1, 26)
        result = chr(65 + digit) + result
    return result


def _literal(value):
    # Excel decodes _xHHHH_ escapes even in inline strings. Protect literal text.
    return re.sub(r'_(?=[xX][0-9a-fA-F]{4}_)', '_x005F_', value)


def _worksheet(sheet):
    table = sheet.table
    root = ET.Element('worksheet', xmlns=_X)
    if not table:
        _add(root, 'sheetData')
        return root
    last = _col(len(table[0]))
    _add(root, 'dimension', ref=f'A1:{last}{len(table)}')
    view = _add(_add(root, 'sheetViews'), 'sheetView', workbookViewId=0, showGridLines=0)
    if sheet.freeze or sheet.freeze_columns:
        pane = 'bottomLeft' if sheet.freeze else 'topRight'
        if sheet.freeze and sheet.freeze_columns:
            pane = 'bottomRight'
        first = _col(sheet.freeze_columns + 1) + ('2' if sheet.freeze else '1')
        split = _add(view, 'pane', topLeftCell=first, activePane=pane, state='frozen')
        if sheet.freeze:
            split.set('ySplit', '1')
        if sheet.freeze_columns:
            split.set('xSplit', str(sheet.freeze_columns))
        _add(view, 'selection', pane=pane, activeCell=first, sqref=first)
    _add(root, 'sheetFormatPr', defaultRowHeight=23)
    cols = _add(root, 'cols')
    widths = []
    for j, column in enumerate(zip(*table), 1):
        longest = max(_width(line) for v in column for line in str(v).split('\n'))
        width = min(58, max(14, math.ceil(longest * 1.15) + 5))
        widths.append(width)
        _add(cols, 'col', min=j, max=j, width=width, customWidth=1)
    body = _add(root, 'sheetData')
    for i, values in enumerate(table, 1):
        lines = max(_lines(str(v), (w - (5 if i == 1 else 2)) / 1.12) for v, w in zip(values, widths))
        row = _add(body, 'row', r=i, ht=min(409, lines * 17 + (14 if i == 1 else 7)), customHeight=1)
        for j, value in enumerate(values, 1):
            style = 1 if i == 1 else 2 + 2 * (i % 2) + (j == 1)
            if i > sheet.data_end:
                style = 6
            cell = _add(row, 'c', r=f'{_col(j)}{i}', s=style)
            if isinstance(value, str):
                cell.set('t', 'inlineStr')
                _add(_add(cell, 'is'), 't', **{'xml:space': 'preserve'}).text = _literal(value)
            elif isinstance(value, bool):
                cell.set('t', 'b')
                _add(cell, 'v').text = str(int(value))
            elif value is not None:
                _add(cell, 'v').text = str(value)
    if sheet.filter:
        _add(root, 'autoFilter', ref=f'A1:{last}{sheet.data_end}')
    return root


def _xlsx(sheets):
    pkg = _Package('xl/workbook.xml')
    book = ET.Element('workbook', {'xmlns': _X, 'xmlns:r': _R})
    _add(_add(book, 'bookViews'), 'workbookView', activeTab=0)
    listing = _add(book, 'sheets')
    links = []
    for i, sheet in enumerate(sheets, 1):
        path = f'worksheets/sheet{i}.xml'
        _add(listing, 'sheet', name=_literal(sheet.name), sheetId=i, **{'r:id': f'rId{i}'})
        links.append(('worksheet', path))
        pkg.part('xl/' + path, _worksheet(sheet), 'spreadsheetml.worksheet')
    pkg.part('xl/workbook.xml', book, 'spreadsheetml.sheet.main')
    pkg.part('xl/styles.xml', _styles(), 'spreadsheetml.styles')
    pkg.rels('xl/_rels/workbook.xml.rels', links + [('styles', 'styles.xml')])
    return pkg.pack()


# PresentationML. Coordinates are points on a 960 x 540 (16:9) canvas.
_NS = {'xmlns:p': _P, 'xmlns:a': _A, 'xmlns:r': _R}
_COLORS = dict(dk1=_INK, lt1='FFFFFF', dk2=_GRAY, lt2=_PAPER, accent1=_TEAL,
               accent2=_MINT, accent3='FFC472', accent4='41839B', accent5='D56443',
               accent6='71915A', hlink='116BA2', folHlink='73588C')
_THEME_KEYS = {'primary': 'dk1', 'accent': 'accent1', 'highlight': 'accent2', 'background': 'lt2'}


def _palette(theme):
    if not isinstance(theme, dict) or set(theme) - _THEME_KEYS.keys():
        raise ValueError('Invalid theme fields')
    colors = _COLORS.copy()  # Never mutate the defaults shared by concurrent requests.
    for key, value in theme.items():
        if not isinstance(value, str) or not re.fullmatch('#?[0-9a-fA-F]{6}', value):
            raise ValueError('Expected an RGB hex color')
        colors[_THEME_KEYS[key]] = value[-6:].upper()
    return colors


def _rgb(color):
    return [int(color[i:i+2], 16) for i in (0, 2, 4)]


def _mix(base, tint, fraction):
    return ''.join(f'{round(b + (t-b)*fraction):02X}' for b, t in zip(_rgb(base), _rgb(tint)))


def _readable(color, background, contrast=4.5):
    # Keep the chosen color when legible; fall back for light covers or dark slides.
    def luminance(rgb):
        channels = [v / 255 for v in _rgb(rgb)]
        linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055)**2.4 for v in channels]
        return sum(v * w for v, w in zip(linear, (.2126, .7152, .0722)))

    fg, bg = luminance(color), luminance(background)
    if (max(fg, bg) + .05) >= contrast * (min(fg, bg) + .05):
        return color
    return '000000' if bg > .179 else 'FFFFFF'


def _fill(parent, color):
    fill = _add(parent, 'a:solidFill')
    _add(fill, 'a:schemeClr' if color == 'phClr' else 'a:srgbClr', val=color)


def _theme(palette):
    theme = ET.Element('a:theme', {'xmlns:a': _A, 'name': 'Grass'})
    elements = _add(theme, 'a:themeElements')
    colors = _add(elements, 'a:clrScheme', name='Grass')
    for key, value in palette.items():
        _add(_add(colors, 'a:' + key), 'a:srgbClr', val=value)
    fonts = _add(elements, 'a:fontScheme', name='Grass')
    for key in ('majorFont', 'minorFont'):
        font = _add(fonts, 'a:' + key)
        for script in ('latin', 'ea', 'cs'):
            _add(font, 'a:' + script, typeface='Microsoft YaHei')
        _add(font, 'a:font', script='Hans', typeface='Microsoft YaHei')
    fmt = _add(elements, 'a:fmtScheme', name='Grass')
    fills = _add(fmt, 'a:fillStyleLst')
    lines = _add(fmt, 'a:lnStyleLst')
    effects = _add(fmt, 'a:effectStyleLst')
    backgrounds = _add(fmt, 'a:bgFillStyleLst')
    for width in (6350, 12700, 19050):
        _fill(fills, 'phClr')
        _fill(_add(lines, 'a:ln', w=width), 'phClr')
        _add(_add(effects, 'a:effectStyle'), 'a:effectLst')
        _fill(backgrounds, 'phClr')
    return theme


def _tree(root, background=None):
    common = _add(root, 'p:cSld')
    if background:
        _fill(_add(_add(common, 'p:bg'), 'p:bgPr'), background)
    tree = _add(common, 'p:spTree')
    nv = _add(tree, 'p:nvGrpSpPr')
    _add(nv, 'p:cNvPr', id=1, name='')
    _add(nv, 'p:cNvGrpSpPr')
    _add(nv, 'p:nvPr')
    _add(tree, 'p:grpSpPr')
    return tree


def _masters(pkg, colors):
    master = ET.Element('p:sldMaster', _NS)
    _tree(master, colors['lt2'])
    mapping = {k: k for k in list(_COLORS)[4:]}
    _add(master, 'p:clrMap', bg1='lt1', tx1='dk1', bg2='lt2', tx2='dk2', **mapping)
    _add(_add(master, 'p:sldLayoutIdLst'), 'p:sldLayoutId', id=2147483649, **{'r:id': 'rId1'})
    styles = _add(master, 'p:txStyles')
    for key in ('titleStyle', 'bodyStyle', 'otherStyle'):
        _add(styles, 'p:' + key)
    layout = ET.Element('p:sldLayout', dict(_NS, type='blank', preserve='1'))
    _tree(layout)
    _add(_add(layout, 'p:clrMapOvr'), 'a:masterClrMapping')
    pkg.part('ppt/slideMasters/slideMaster1.xml', master, 'presentationml.slideMaster')
    pkg.part('ppt/slideLayouts/slideLayout1.xml', layout, 'presentationml.slideLayout')
    pkg.part('ppt/theme/theme1.xml', _theme(colors), 'theme')
    pkg.rels('ppt/slideMasters/_rels/slideMaster1.xml.rels', [
        ('slideLayout', '../slideLayouts/slideLayout1.xml'), ('theme', '../theme/theme1.xml')])
    pkg.rels('ppt/slideLayouts/_rels/slideLayout1.xml.rels', [('slideMaster', '../slideMasters/slideMaster1.xml')])


def _shape(tree, label, x, y, w, h, fill=None, geometry='rect'):
    shape = _add(tree, 'p:sp')
    nv = _add(shape, 'p:nvSpPr')
    _add(nv, 'p:cNvPr', id=len(tree) - 1, name=label)
    _add(nv, 'p:cNvSpPr', txBox=int(fill is None))
    _add(nv, 'p:nvPr')
    props = _add(shape, 'p:spPr')
    xfrm = _add(props, 'a:xfrm')
    _add(xfrm, 'a:off', x=round(x*12700), y=round(y*12700))
    _add(xfrm, 'a:ext', cx=round(w*12700), cy=round(h*12700))
    _add(_add(props, 'a:prstGeom', prst=geometry), 'a:avLst')
    if fill:
        _fill(props, fill)
    else:
        _add(props, 'a:noFill')
    _add(_add(props, 'a:ln'), 'a:noFill')
    return shape


def _box(tree, label, text, x, y, w, h, size, color=_INK, bold=False, anchor='ctr', align='l'):
    # Leave a safety margin for different Latin fonts. Office can shrink further
    # if the local font metrics differ; the text itself remains one editable run.
    while size > 14 and _lines(text, w / (size * .56)) * size * 1.45 > h:
        size -= 1
    body = _add(_shape(tree, label, x, y, w, h), 'p:txBody')
    props = _add(body, 'a:bodyPr', wrap='square', anchor=anchor, lIns=0, tIns=0, rIns=0, bIns=0)
    _add(props, 'a:normAutofit')
    _add(body, 'a:lstStyle')
    p = _add(body, 'a:p')
    _add(_add(p, 'a:pPr', algn=align, latinLnBrk=1, eaLnBrk=1), 'a:buNone')
    run = _add(p, 'a:r')
    style = _add(run, 'a:rPr', lang='zh-CN', sz=size * 100, b=int(bold))
    _fill(style, color)
    _add(style, 'a:latin', typeface='Microsoft YaHei')
    _add(style, 'a:ea', typeface='Microsoft YaHei')
    _add(run, 'a:t').text = text


def _bar_chart(tree, bars, top, space, ink, accent, paper):
    # Normalize before subtracting extrema: opposite signs can span more than a float.
    scale = max(abs(v) for _, v, _ in bars) or 1
    ratios = [v / scale for _, v, _ in bars]
    low, high = min(0, *ratios), max(0, *ratios)
    label_w = max(98, max(_width(label) for label, _, _ in bars) * 8 + 6)
    value_w = max(92, max(_width(text) for _, _, text in bars) * 8 + 6)
    left, right = 58 + label_w + 16, 902 - value_w - 16
    span = (right - left) / (high - low or 1)
    zero = left - low * span
    step = min(84, space / len(bars))
    top += (space - len(bars) * step) / 2
    height = min(34, step * .52)
    track = _mix(paper, ink, .09)
    accent = _readable(accent, track, contrast=1.5)
    for i, ((label, value, text), ratio) in enumerate(zip(bars, ratios), 1):
        y = top + (i - 1) * step
        mid = y + step / 2
        _box(tree, f'类别 {i}', label, 58, y, label_w, step, 19, ink)
        _shape(tree, f'底轨 {i}', left, mid - height / 2, right - left, height, track)
        if value:
            width = max(1 / 12700, abs(ratio) * span)
            x = zero - width if value < 0 else zero
            _shape(tree, f'数据条 {i}', x, mid - height / 2, width, height, accent)
        else:
            _shape(tree, f'零值 {i}', zero - 3, mid - 3, 6, 6, ink, 'ellipse')
        _box(tree, f'数值 {i}', text, right + 16, y, value_w, step, 20, ink, True, align='r')
    _shape(tree, '零轴', zero - .5, top, 1, step * len(bars), ink)


def _slide(page, index, total, colors):
    title, sub, points, start, bars = page
    primary, paper = colors['dk1'], colors['lt2']
    accent, highlight = colors['accent1'], colors['accent2']
    cover = title and not (points or bars)
    background = primary if cover else paper
    root = ET.Element('p:sld', _NS)
    tree = _tree(root, background)
    _add(_add(root, 'p:clrMapOvr'), 'a:masterClrMapping')
    if not title:
        return root
    ink = _readable('FFFFFF' if cover else primary, background)
    emphasis = _readable(highlight if cover else accent, background)
    line = '416464' if cover else 'C5D8D1'
    if colors != _COLORS:
        line = _mix(background, ink, .22)
    _shape(tree, '页脚线', 58, 483, 763, 1, line)
    _box(tree, '页码', f'{index:02}   /   {total:02}', 841, 469, 95, 28, 14, emphasis, True)
    if cover:
        # Section/cover: abstract rising skyline and sun, all native shapes.
        _shape(tree, '日轮', 767, 80, 108, 108, colors['accent3'], 'ellipse')
        shade = '1E5958' if colors == _COLORS else _mix(primary, accent, .5)
        for j, color in enumerate((shade, accent, highlight)):
            _shape(tree, '阶梯', 662 + j*84, 324 - j*58, 72, 98 + j*58, color)
        _shape(tree, '题签', 58, 91, 65, 6, highlight)
        _box(tree, '标题', title, 58, 116 if sub else 145, 570, 182, 49, ink, True)
        if sub:
            _box(tree, '副标题', sub, 60, 311, 560, 124, 23, emphasis, anchor='t')
        return root

    _shape(tree, '题签', 58, 34, 47, 5, accent)
    _box(tree, '标题', title, 56, 46, 850, 82, 36, ink, True)
    if sub:
        _box(tree, '副标题', sub, 58, 129, 844, 48, 19, _readable(colors['dk2'], paper))
    top = 190 if sub else 138
    space = 462 - top
    if bars:
        _bar_chart(tree, bars, top, space, ink, accent, paper)
    elif len(points) == 1:
        _shape(tree, '重点线', 58, top + 15, 6, space - 30, accent)
        _box(tree, '重点', points[0], 96, top, 788, space, 34, emphasis, True)
    elif len(points) <= 3 and max(map(_width, points)) <= 88:
        span = 870 / len(points)
        for j, point in enumerate(points):
            x = 58 + span*j
            _shape(tree, '分栏线', x, top + 7, span - 29, 2, accent)
            _box(tree, '序号', f'{start+j:02}', x, top + 21, 100, 62, 36, emphasis, True)
            _box(tree, '要点', point, x, top + 95, span - 30, space - 96, 24, ink, anchor='t')
    else:
        heights = list(map(_row_height, points))
        extra = (space - sum(heights)) / len(points)
        y = top
        for j, point in enumerate(points):
            h = heights[j] + extra
            _shape(tree, '分隔线', 58, y, 844, 1, line)
            _box(tree, '序号', f'{start+j:02}', 58, y + 1, 60, h - 2, 19, emphasis, True)
            _box(tree, '要点', point, 133, y + 1, 765, h - 2, 22, ink)
            y += h
    return root


def _pptx(content):
    colors, pages = content
    pkg = _Package('ppt/presentation.xml')
    _masters(pkg, colors)
    pres = ET.Element('p:presentation', _NS)
    _add(_add(pres, 'p:sldMasterIdLst'), 'p:sldMasterId', id=2147483648, **{'r:id': 'rId1'})
    listing = _add(pres, 'p:sldIdLst')
    links = [('slideMaster', 'slideMasters/slideMaster1.xml')]
    for i, page in enumerate(pages, 1):
        path = f'slides/slide{i}.xml'
        links.append(('slide', path))
        _add(listing, 'p:sldId', id=255+i, **{'r:id': f'rId{i+1}'})
        pkg.part('ppt/' + path, _slide(page, i, len(pages), colors), 'presentationml.slide')
        pkg.rels(f'ppt/slides/_rels/slide{i}.xml.rels', [('slideLayout', '../slideLayouts/slideLayout1.xml')])
    _add(pres, 'p:sldSz', cx=12192000, cy=6858000, type='screen16x9')
    _add(pres, 'p:notesSz', cx=6858000, cy=9144000)
    pkg.part('ppt/presentation.xml', pres, 'presentationml.presentation.main')
    pkg.rels('ppt/_rels/presentation.xml.rels', links)
    return pkg.pack()


def _check_table(root, sheet):
    table = sheet.table
    rows = root.findall(f'.//{{{_X}}}row')
    if len(rows) != len(table) or root.find(f'.//{{{_X}}}f') is not None:
        raise OSError('Invalid worksheet data')
    if table:
        expected = f'A1:{_col(len(table[0]))}{sheet.data_end}' if sheet.filter else None
        filtering = root.find(f'{{{_X}}}autoFilter')
        if (filtering.get('ref') if filtering is not None else None) != expected:
            raise OSError('Worksheet filter mismatch')
        pane = root.find(f'.//{{{_X}}}pane')
        if (pane is not None) != bool(sheet.freeze or sheet.freeze_columns):
            raise OSError('Worksheet freeze mismatch')
        if pane is not None and (pane.get('state') != 'frozen'
                                 or pane.get('xSplit', '0') != str(sheet.freeze_columns)
                                 or pane.get('ySplit', '0') != str(int(sheet.freeze))):
            raise OSError('Worksheet freeze mismatch')
    for i, (row, values) in enumerate(zip(rows, table), 1):
        if len(row) != len(values):
            raise OSError('Worksheet width mismatch')
        for j, (cell, value) in enumerate(zip(row, values), 1):
            if isinstance(value, str):
                expected = ('inlineStr', _literal(value))
            elif isinstance(value, bool):
                expected = ('b', str(int(value)))
            else:
                expected = ('n', '' if value is None else str(value))
            if (cell.get('r') != f'{_col(j)}{i}' or
                    (cell.get('t', 'n'), ''.join(cell.itertext())) != expected):
                raise OSError('Worksheet cell mismatch')


def _verify(path, kind, content):
    ppt = kind == 'create_pptx'
    main = 'ppt/presentation.xml' if ppt else 'xl/workbook.xml'
    mime = 'presentationml.presentation.main+xml' if ppt else 'spreadsheetml.sheet.main+xml'
    with ZipFile(path) as z:
        if z.testzip():
            raise OSError('Office archive CRC mismatch')
        types = ET.fromstring(z.read('[Content_Types].xml'))
        overrides = {item.get('PartName'): item.get('ContentType') for item in types if 'PartName' in item.attrib}
        if overrides.get('/' + main) != _MIME + mime or any(
                not value.endswith('+xml') for value in overrides.values()):
            raise OSError('Invalid Office content types')
        for part in z.namelist():
            if part.endswith('.rels'):
                links = ET.fromstring(z.read(part))
                if any(link.get('TargetMode', 'Internal') != 'Internal' for link in links):
                    raise OSError('External relationship')
            elif part.startswith(('ppt/slideMasters/', 'ppt/slideLayouts/', 'xl/styles.xml')):
                ET.fromstring(z.read(part))
        root = ET.fromstring(z.read(main))
        if ppt:
            colors, pages = content
            scheme = ET.fromstring(z.read('ppt/theme/theme1.xml')).find(f'.//{{{_A}}}clrScheme')
            if scheme is None or any(scheme.find(f'{{{_A}}}{key}/{{{_A}}}srgbClr[@val="{val}"]') is None
                                     for key, val in colors.items()):
                raise OSError('Presentation palette mismatch')
            if len(root.findall(f'.//{{{_P}}}sldId')) != len(pages):
                raise OSError('Slide count mismatch')
            for i, (title, sub, points, _, bars) in enumerate(pages, 1):
                slide = ET.fromstring(z.read(f'ppt/slides/slide{i}.xml'))
                text = [t.text for t in slide.iter(f'{{{_A}}}t')]
                if any(s and s not in text for s in [title, sub, *points]):
                    raise OSError('Slide text mismatch')
                if bars:
                    shapes = {s.find(f'.//{{{_P}}}cNvPr').get('name'): s.findtext(f'.//{{{_A}}}t')
                              for s in slide.iter(f'{{{_P}}}sp') if s.find(f'.//{{{_P}}}cNvPr') is not None}
                    for j, (label, value, display) in enumerate(bars, 1):
                        marker = f'数据条 {j}' if value else f'零值 {j}'
                        if (marker not in shapes or shapes.get(f'类别 {j}') != label
                                or shapes.get(f'数值 {j}') != display):
                            raise OSError('Slide chart mismatch')
        else:
            if [s.get('name') for s in root.iter(f'{{{_X}}}sheet')] != [_literal(s.name) for s in content]:
                raise OSError('Worksheet list mismatch')
            for i, sheet in enumerate(content, 1):
                _check_table(ET.fromstring(z.read(f'xl/worksheets/sheet{i}.xml')), sheet)


def write(folder: Path, kind: str, name: str, data: str) -> Path:
    """After approval only. Never infer a destination from model-supplied content."""
    if _filename(kind, name) != name:
        raise ValueError('Expected approved filename with extension')
    if (not folder.is_absolute() or '..' in folder.parts or not folder.is_dir()
            or folder.is_symlink() or (hasattr(folder, 'is_junction') and folder.is_junction())):
        raise ValueError('Expected an existing absolute desktop directory')
    folder = folder.resolve(strict=True)
    content = _validate(kind, _object(data))
    raw = _pptx(content) if kind == 'create_pptx' else _xlsx(content)
    f = tempfile.NamedTemporaryFile(dir=folder, prefix='.grass-', suffix='.tmp', delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write(raw)
        try:
            _verify(tmp, kind, content)
        except (KeyError, ET.ParseError) as e:
            raise OSError('Missing or malformed Office part') from e
        for i in range(1, 1001):
            dest = folder / (name if i == 1 else f'{name[:-5]} ({i}){name[-5:]}')
            try:
                if os.name == 'nt':
                    tmp.rename(dest)  # Windows rename cannot replace an existing file.
                else:
                    os.link(tmp, dest)
            except FileExistsError:
                continue
            if dest.read_bytes() != raw:
                raise OSError('Office read-back mismatch')
            return dest
        raise FileExistsError('No available filename')
    finally:
        tmp.unlink(missing_ok=True)
