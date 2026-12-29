"""Package and verify a new standalone Grass directory. Never overwrite a prior release."""
from pathlib import Path
import hashlib, shutil, sys, zipfile
here = Path(__file__).resolve().parent
base = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else here.parents[1]/'outputs'
version = 'Grass-1.0.1'
release = base/version
root = here/'dist/Grass'

def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def keep(p):
    return (p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts
            and p.suffix.lower() not in {'.pyc','.pyo','.log','.tmp','.key','.pfx','.db','.sqlite'}
            and p.name.lower() not in {'smoke.exe','miniskydive.exe','.env','settings.dat','settings.json','.lock'})

files = {p.relative_to(root).as_posix():p for d in ['engine','runtime','models'] for p in (root/d).rglob('*') if keep(p)}
files={k:v for k,v in files.items() if not k.startswith(('models/kokoro/dict/','models/kokoro/espeak-ng-data/','models/kokoro/lexicon-gb-en'))}
for n,sha in [('model.int8.onnx','6fecfd4acbca77f759df4236dfd67b029942147cc04c033999e794d950cad467'),('voices.bin','e64a5a581d8c2a350d848f51c3121657cd83aa07ed6109172177345874a7244c')]:
    if digest(files['models/kokoro/'+n])!=sha: raise ValueError('Speech model integrity failure: '+n)
for sid in (10,5,13,3,58,68):
    if files[f'models/kokoro/{sid}.wav'].stat().st_size<24000: raise ValueError('Missing preview')
for n in ['Grass.exe','Locator.exe','StartApps.exe','runtime-versions.txt']: files[n]=root/n
for n in ['使用说明.txt','NOTICE.txt']: files[n]=here/n
for n in ['engine/host.py','engine/media.py','engine/upstream/LICENSE','runtime/python.exe','models/silero_vad.onnx','models/sensevoice/model.int8.onnx','Grass.exe']:
    if not files[n].stat().st_size: raise ValueError(n)
for n in [p.relative_to(here).as_posix() for p in (here/'engine').glob('*.py')]:
    if digest(files[n])!=digest(here/n): raise ValueError('Restage '+n)
source = {n:p for n,p in files.items() if n.startswith('engine/') or n in ('使用说明.txt','NOTICE.txt','runtime-versions.txt')}
for p in (here/'ui').iterdir():
    if p.is_file() and (p.suffix in {'.cs','.xaml','.ico'} or p.name in {'app.manifest','build.ps1'}): source['ui/'+p.name]=p
for n in ['开发说明.txt','release.py','test_host.py','test_documents.py','test_voice.py','test_upgrade.py','test_office.py','test_adobe.py','test_local_setup.py','test_apps.py','test_integration.py','test_media.py','smoke.cs','stage.py']: source[n]=here/n
for n in ('Film.cs','narrate.py','build.ps1'):
    if (here/'promo'/n).exists():source['promo/'+n]=here/'promo'/n
release.mkdir(parents=True, exist_ok=False)

def pack(name, contents, folder):
    zipname=release/(version+'-'+name+'.zip')
    with zipfile.ZipFile(zipname,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
        for n,p in sorted(contents.items()): z.write(p,folder+'/'+n)
    print(zipname.name, len(contents), 'files,',zipname.stat().st_size,'bytes',flush=True)
    return zipname

appzip=pack('win-x64',files,'Grass')
srczip=pack('source',source,version+'-source')
with zipfile.ZipFile(srczip) as z:
    if z.testzip(): raise ValueError('Source archive CRC error')
with zipfile.ZipFile(appzip) as z: z.extractall(release)
app=release/'Grass'
for name,p in files.items():
    if digest(app/name)!=digest(p): raise ValueError('Verification failed: '+name)
for n in ['tools.png','game.png','layout.png','bar.png','glow.png','glow-right.png','mark.png']:
    if (here/'ui/checks'/n).exists(): shutil.copyfile(here/'ui/checks'/n,release/n)
for n in ('halo.mp4','Grass-1.0.mp4','show.jpg'):
    if (here/'promo'/n).exists():shutil.copyfile(here/'promo'/n,release/n)
(release/'SHA256.txt').write_text(''.join(digest(p)+'  '+p.relative_to(release).as_posix()+'\n' for p in (appzip,srczip,app/'Grass.exe',app/'Locator.exe',app/'StartApps.exe')),encoding='ascii')
print('SHA-256 verified every extracted file:',release,flush=True)
