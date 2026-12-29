"""Typed desktop document tool. Never interpret content as a shell command or a path."""
from __future__ import annotations
import ctypes
import io
import json
import os
import re
import tempfile
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
TYPES = b'''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>'''
RELS = b'''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'''


def desktop():
    buf=ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None,0x10,None,0,buf)!=0 or not buf.value:
        raise OSError('Desktop unavailable')
    target=Path(buf.value)
    if not target.is_absolute() or not target.is_dir(): raise OSError('Desktop unavailable')
    return target


def parse_docx(payload):
    obj=json.loads(payload or '{}')
    if not isinstance(obj,dict) or set(obj)-{'name','text'}: raise ValueError('Unexpected document fields')
    name=obj.get('name','新建文档.docx')
    text=obj.get('text','')
    if not isinstance(name,str) or not isinstance(text,str) or len(text)>50000: raise ValueError('Invalid field')
    if not name.casefold().endswith('.docx'): name+='.docx'
    base=name[:-5]
    if (not base or base!=base.strip(' .') or len(name.encode('utf-16-le'))>360
        or PureWindowsPath(name).is_reserved() or re.search(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]',name)
        or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]',text)):
        raise ValueError('Invalid filename or text')
    return name, text.replace('\r\n','\n').replace('\r','\n')


def make_docx(text):
    doc=ET.Element('w:document',{'xmlns:w':W})
    body=ET.SubElement(doc,'w:body')
    for line in text.split('\n'):
        p=ET.SubElement(body,'w:p')
        if line:
            r=ET.SubElement(p,'w:r')
            for i,chunk in enumerate(line.split('\t')):
                if i: ET.SubElement(r,'w:tab')
                ET.SubElement(r,'w:t',{'xml:space':'preserve'}).text=chunk
    ET.SubElement(body,'w:sectPr')
    buf=io.BytesIO()
    with ZipFile(buf,'w',compression=ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml',TYPES)
        z.writestr('_rels/.rels',RELS)
        z.writestr('word/document.xml',ET.tostring(doc,encoding='utf-8',xml_declaration=True))
    return buf.getvalue()


def write_docx(folder,name,text):
    # Stage and validate next to the destination, then publish without replacing an existing file.
    data=make_docx(text)
    f=tempfile.NamedTemporaryFile(dir=folder,prefix='.grass-',suffix='.tmp',delete=False)
    tmp=Path(f.name)
    try:
        with f: f.write(data)
        with ZipFile(tmp) as archive:
            if archive.testzip() or not ET.fromstring(archive.read('word/document.xml')).findall('w:body/w:p',{'w':W}):
                raise OSError('Invalid DOCX')
        for i in range(1,1001):
            dest=folder/(name if i==1 else f'{name[:-5]} ({i}).docx')
            try:
                if os.name=='nt': tmp.rename(dest)  # Windows rename fails if destination already exists.
                else: os.link(tmp,dest)
            except FileExistsError: continue
            if dest.read_bytes()!=data: raise OSError('Read-back mismatch')
            return dest
        raise FileExistsError('No available filename')
    finally:
        tmp.unlink(missing_ok=True)


def invalid_shell(command):
    """Reject a mixed plan, never silently trim and then run a fragment of it."""
    if re.match(r'(?i)^\s*(?:powershell|pwsh)(?:\.exe)?\s+',command):
        # A quoted -Command followed by model narration is not a standalone script.
        if re.search(r'''(?is)\s-(?:command|c)\s+(["']).*?\1\s+(?:[—–]|--?\s+|then\b|and\s+(?:then|say|verify|done)\b|然后|接着|再检查)''',command):
            return '命令中夹有说明文字，未执行。请重新规划，只提交一条独立命令，验证和回复分步进行。'
    if re.search(r'(?i)\bWord\.Application\b',command) and re.search(r'(?i)\.Documents\s*\.\s*Add\b',command) and re.search(r'(?i)\.Visible\s*=\s*\$false\b',command):
        return '未启动隐藏的 Word 实例。新建桌面文档请改用 create_docx；其他任务请使用可见窗口。'
    return None
