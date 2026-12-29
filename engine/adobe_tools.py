"""Constrained Adobe layer description -> local ExtendScript, no model-authored code."""
from pathlib import Path
import json,re,subprocess,tempfile,time,winreg

APPS={'compose_ae':('AfterFX.exe','After Effects'),'compose_ps':('Photoshop.exe','Photoshop')}
PROMPT = (
    'For new editable designs use compose_ps (Photoshop) or compose_ae (After Effects) followed by ONE JSON object, never scripts, paths, overwrite or save. '
    'Example: {"name":"Title","width":1920,"height":1080,"background":"#192134","layers":[{"type":"rect","x":80,"y":100,"width":640,"height":180,"color":"#5544DD"},{"text":"Hello","x":120,"y":220,"size":80,"color":"#FFFFFF"}]}. '
    '1-40 layers bottom to top. '
    'Integer pixel x,y: untransformed top left for rectangles (width,height 1-7680), baseline origin for text (default type, size 4-1000). '
    'Optional opacity 0-100. '
    'PS text only: align left (default), center or right relative to x; optional integer tracking (-1000 to 1000, 1/1000 em) and leading (1-1296 pt). '
    'AE only: duration (1-120 seconds, default 6), fps (1-60), per-layer scale (0-1000 percent), rotation (-3600 to 3600 degrees). '
    'Optional AE keys: up to 100 rows [seconds,x,y,opacity] or [seconds,x,y,opacity,scale,rotation], same length throughout each layer, strictly increasing times within duration. '
    'Keys override static values for animated properties; rectangles pivot around their center. '
    'Design for the user\'s specific content. '
    'Launch only means dispatched: inspect the visible result and do not repeat the creation request.'
)


def executable(kind,paths):
    expected=APPS[kind][0]
    choices=[paths.get(kind)]
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\'+expected) as key:
            choices.append(winreg.QueryValueEx(key,'')[0].strip('"'))
    except OSError:pass
    for name in choices:
        if not name:continue
        p=Path(name)
        if p.is_absolute() and re.fullmatch('[A-Za-z]:',p.drive) and p.name.lower()==expected.lower() and p.is_file():return p
    raise FileNotFoundError(expected)


_SCALE = (0, 1000)
_ROTATION = (-3600, 3600)


def _number(value, lo, hi, *, decimal=False):
    if type(value) not in ((int, float) if decimal else (int,)) or not lo <= value <= hi:
        raise ValueError('number out of range')
    return value


def _color(value, internal):
    if internal:
        if not isinstance(value, list) or len(value) != 3:
            raise ValueError('invalid RGB')
        return [_number(v, 0, 255) for v in value]
    if not isinstance(value, str) or not re.fullmatch('#[0-9a-fA-F]{6}', value):
        raise ValueError('expected #RRGGBB')
    return [int(value[i:i+2], 16) for i in (1, 3, 5)]


def _string(value, limit, internal):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError('invalid text')
    if internal:  # parse() converts newlines to Adobe paragraph breaks.
        value = value.replace('\r', '\n')
    if re.search(r'[\x00-\x09\x0b-\x1f\u202a-\u202e\u2066-\u2069\ud800-\udfff]', value):
        raise ValueError('invalid control character')
    return value.replace('\n', '\r')


def _keys(rows, w, h, duration):
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError('invalid keyframes')
    result = []
    last = -1
    for row in rows:
        if not isinstance(row, list) or len(row) not in (4, 6) or len(row) != len(rows[0]):
            raise ValueError('expected uniform 4- or 6-column keyframes')
        seconds = _number(row[0], 0, duration, decimal=True)
        if seconds <= last:
            raise ValueError('keyframe times must increase')
        last = seconds
        key = [seconds, _number(row[1], -w, 2*w), _number(row[2], -h, 2*h),
               _number(row[3], 0, 100)]
        if len(row) == 6:
            key.extend([_number(row[4], *_SCALE, decimal=True),
                        _number(row[5], *_ROTATION, decimal=True)])
        result.append(key)
    return result


def _layer(item, ae, w, h, duration, internal):
    if not isinstance(item, dict) or item.get('type', 'text') not in ('rect', 'text'):
        raise ValueError('invalid layer type')
    rect = item.get('type') == 'rect'
    color = 'rgb' if internal else 'color'
    fields = {'type', 'x', 'y', color, 'opacity'}
    fields.update(('width', 'height') if rect else ('text', 'size'))
    if ae:
        fields.update(('keys', 'scale', 'rotation'))
    elif not rect:
        fields.update(('align', 'tracking', 'leading'))
    if internal:  # Legacy normalized PS layers include an empty keys list.
        fields.add('keys')
    if set(item) - fields or (not ae and item.get('keys', []) != []):
        raise ValueError('unsupported layer field')

    layer = dict(x=_number(item.get('x'), -w, 2*w), y=_number(item.get('y'), -h, 2*h),
                 rgb=_color(item.get(color), internal), keys=_keys(item.get('keys', []), w, h, duration))
    if rect:
        layer.update(type='rect', width=_number(item.get('width'), 1, 7680),
                     height=_number(item.get('height'), 1, 7680))
    else:
        layer.update(text=_string(item.get('text'), 600, internal), size=_number(item.get('size'), 4, 1000))
    if 'opacity' in item:
        layer['opacity'] = _number(item['opacity'], 0, 100)
    if 'scale' in item:
        layer['scale'] = _number(item['scale'], *_SCALE, decimal=True)
    if 'rotation' in item:
        layer['rotation'] = _number(item['rotation'], *_ROTATION, decimal=True)
    if 'align' in item:
        if item['align'] not in ('left', 'center', 'right'):
            raise ValueError('invalid text alignment')
        layer['align'] = item['align']
    if 'tracking' in item:
        layer['tracking'] = _number(item['tracking'], -1000, 1000)
    if 'leading' in item:
        layer['leading'] = _number(item['leading'], 1, 1296)
    return layer


def _design(kind, obj, *, internal=False):
    # The model schema and the legacy parse() payload use different dimension/color names.
    if not isinstance(kind, str) or kind not in APPS or not isinstance(obj, dict):
        raise ValueError('invalid design')
    ae = kind == 'compose_ae'
    width, height, background = ('w', 'h', 'bg') if internal else ('width', 'height', 'background')
    fields = {width, height, background, 'name', 'layers'}
    if ae or internal:
        fields.update(('duration', 'fps'))
    if set(obj) - fields:
        raise ValueError('unsupported design field')
    w = _number(obj.get(width), 64, 7680)
    h = _number(obj.get(height), 64, 7680)
    layers = obj.get('layers')
    if w*h > 34000000 or not isinstance(layers, list) or not 1 <= len(layers) <= 40:
        raise ValueError('invalid canvas or layer count')
    duration = _number(obj.get('duration', 6), 1, 120)
    fps = _number(obj.get('fps', 30), 1, 60)
    if not ae and (duration, fps) != (6, 30):
        raise ValueError('animation requires AE')
    return dict(w=w, h=h, bg=_color(obj.get(background, '#ffffff'), internal),
                name=_string(obj.get('name'), 80, internal),
                layers=[_layer(item, ae, w, h, duration, internal) for item in layers],
                duration=duration, fps=fps)


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON field')
    return obj


def parse(kind, body):
    if not isinstance(body, (str, bytes, bytearray)) or len(body) > 64000:
        raise ValueError('invalid design input')
    obj = json.loads(body, object_pairs_hook=_unique_object)
    data = _design(kind, obj)
    label = f"{APPS[kind][1]} · 新建 {data['name']} · {data['w']} × {data['h']}"
    rects = sum(layer.get('type') == 'rect' for layer in data['layers'])
    details = (f"{label}\n创建可编辑图层：文字 {len(data['layers'])-rects}，矩形 {rects}。不覆盖或保存原文件。\n"
               + json.dumps(obj, ensure_ascii=False, indent=1))
    return label, details, data


AE='''function rgb(a){return [a[0]/255,a[1]/255,a[2]/255];}
app.beginUndoGroup("Grass");
try {
 if(!app.project)app.newProject();
 var c=app.project.items.addComp(d.name,d.w,d.h,1,d.duration,d.fps);
 c.layers.addSolid(rgb(d.bg),"Background",d.w,d.h,1,d.duration);
 for(var i=0;i<d.layers.length;i++){
  var a=d.layers[i],l,dx=0,dy=0;
  if(a.type==="rect"){
   l=c.layers.addShape();l.name="Rectangle "+(i+1);
   var contents=l.property("ADBE Root Vectors Group");
   var rect=contents.addProperty("ADBE Vector Shape - Rect");
   rect.property("ADBE Vector Rect Size").setValue([a.width,a.height]);
   rect.property("ADBE Vector Rect Position").setValue([0,0]);
   var fill=contents.addProperty("ADBE Vector Graphic - Fill");
   fill.property("ADBE Vector Fill Color").setValue(rgb(a.rgb));
   dx=a.width/2;dy=a.height/2;
  }else{
   l=c.layers.addText(a.text);
   var src=l.property("ADBE Text Properties").property("ADBE Text Document"),t=src.value;
   t.fontSize=a.size;t.applyFill=true;t.fillColor=rgb(a.rgb);
   t.justification=ParagraphJustification.LEFT_JUSTIFY;src.setValue(t);
  }
  var tr=l.property("ADBE Transform Group"),p=tr.property("ADBE Position"),o=tr.property("ADBE Opacity");
  var s=tr.property("ADBE Scale"),r=tr.property("ADBE Rotate Z");
  tr.property("ADBE Anchor Point").setValue([0,0]);p.setValue([a.x+dx,a.y+dy]);
  if(a.opacity!=null)o.setValue(a.opacity);
  if(a.scale!=null)s.setValue([a.scale,a.scale]);
  if(a.rotation!=null)r.setValue(a.rotation);
  for(var j=0;j<a.keys.length;j++){
   var k=a.keys[j];p.setValueAtTime(k[0],[k[1]+dx,k[2]+dy]);o.setValueAtTime(k[0],k[3]);
   if(k.length===6){s.setValueAtTime(k[0],[k[4],k[4]]);r.setValueAtTime(k[0],k[5]);}
  }
 }
 c.openInViewer();
}finally{app.endUndoGroup();}'''
PS='''function rgb(a){var color=new SolidColor();color.rgb.red=a[0];color.rgb.green=a[1];color.rgb.blue=a[2];return color;}
function rectangle(a){
 var id=stringIDToTypeID,cid=charIDToTypeID,make=new ActionDescriptor(),ref=new ActionReference();
 ref.putClass(id("contentLayer"));make.putReference(id("null"),ref);
 var layer=new ActionDescriptor(),fill=new ActionDescriptor(),color=new ActionDescriptor();
 color.putDouble(cid("Rd  "),a.rgb[0]);color.putDouble(cid("Grn "),a.rgb[1]);color.putDouble(cid("Bl  "),a.rgb[2]);
 fill.putObject(id("color"),id("RGBColor"),color);
 layer.putObject(id("type"),id("solidColorLayer"),fill);
 var bounds=new ActionDescriptor(),px=id("pixelsUnit");
 bounds.putUnitDouble(id("top"),px,a.y);bounds.putUnitDouble(id("left"),px,a.x);
 bounds.putUnitDouble(id("bottom"),px,a.y+a.height);bounds.putUnitDouble(id("right"),px,a.x+a.width);
 layer.putObject(cid("Shp "),cid("Rctn"),bounds);
 var style=new ActionDescriptor();style.putBoolean(id("strokeEnabled"),false);style.putBoolean(id("fillEnabled"),true);
 layer.putObject(id("strokeStyle"),id("strokeStyle"),style);
 make.putObject(id("using"),id("contentLayer"),layer);
 executeAction(id("make"),make,DialogModes.NO);
 return doc.activeLayer;
}
var doc=app.documents.add(UnitValue(d.w,"px"),UnitValue(d.h,"px"),72,d.name,NewDocumentMode.RGB,DocumentFill.WHITE);
doc.selection.selectAll();doc.selection.fill(rgb(d.bg));doc.selection.deselect();
for(var i=0;i<d.layers.length;i++){
 var a=d.layers[i],l;
 if(a.type==="rect"){
  l=rectangle(a);l.name="Rectangle "+(i+1);
 }else{
  l=doc.artLayers.add();l.kind=LayerKind.TEXT;
  var t=l.textItem;t.contents=a.text;t.size=UnitValue(a.size,"pt");t.color=rgb(a.rgb);
  t.justification=a.align==="center"?Justification.CENTER:(a.align==="right"?Justification.RIGHT:Justification.LEFT);
  if(a.tracking!=null)t.tracking=a.tracking;
  if(a.leading!=null){t.useAutoLeading=false;t.leading=UnitValue(a.leading,"pt");}
  t.position=[UnitValue(a.x,"px"),UnitValue(a.y,"px")];
 }
 if(a.opacity!=null)l.opacity=a.opacity;
}'''


def script(kind,data):
    # Rebuild only allowlisted fields, even when called directly with a mutated payload.
    data = _design(kind, data, internal=True)
    def js(value):
        if isinstance(value,str):
            b=value.encode('utf-16-be');return '"'+''.join('\\u'+b[i:i+2].hex() for i in range(0,len(b),2))+'"'
        if isinstance(value,dict):return '{'+','.join('"'+k+'":'+js(v) for k,v in value.items())+'}'
        if isinstance(value,list):return '['+','.join(map(js,value))+']'
        return json.dumps(value,allow_nan=False)
    return '(function(){\nvar d='+js(data)+';\n'+(AE if kind=='compose_ae' else PS)+'\n})();\n'


def launch(kind,exe,data,folder):
    source = script(kind, data)
    folder.mkdir(parents=True,exist_ok=True)
    for old in folder.glob('grass-*.jsx'):
        try:
            if not old.is_symlink() and time.time()-old.stat().st_mtime>86400:old.unlink()
        except OSError:pass
    with tempfile.NamedTemporaryFile('w',encoding='ascii',dir=folder,prefix='grass-',suffix='.jsx',delete=False) as f:
        f.write(source)
    args=[str(exe)]+(['-r'] if kind=='compose_ae' else [])+[f.name]
    subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,cwd=exe.parent)
