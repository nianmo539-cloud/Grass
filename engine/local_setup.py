"""Optional, resumable install of official Ollama portable + Qwen3-VL; no service registration."""
from pathlib import Path
import hashlib,os,sys,time,subprocess,json,shutil,zipfile,concurrent.futures as cf,threading,urllib.request,re
ROOT=Path(os.environ.get('GRASS_MODEL_HOME') or ('E:/GrassLocal/Qwen3VL-2B' if Path('E:/').is_dir() else str(Path(os.environ['LOCALAPPDATA'])/'Grass/Local/Qwen3VL-2B')))
MODEL='qwen3-vl:2b'
BIN=ROOT/'portable'/'ollama.exe'
MAN=ROOT/'models/manifests/registry.ollama.ai/library/qwen3-vl/2b'
PORT=17543
URL=f'http://127.0.0.1:{PORT}'
ZIP=('https://github.com/ollama/ollama/releases/download/v0.40.26/ollama-windows-amd64.zip',1812044673,'29af00634c3e9122d0c48bc4973b96b5a1fd62ce359b0a25043c36c522bfc891')
MODEL_HASH='ebabfa59b71a5b96e0281ec2994977e785284e0939807a99fc340dec3c6f10de'
PREFIX='https://registry.ollama.ai/v2/library/qwen3-vl/'
BLOCK=4*1024**2

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def fetch(url,size,digest,path,report):
    if path.exists() and sha(path)==digest:report(size,size);return
    path.parent.mkdir(parents=True,exist_ok=True)
    cache=ROOT/'download'/digest; cache.mkdir(parents=True,exist_ok=True)
    def part(i):
        start=i*BLOCK;end=min(start+BLOCK,size)-1;n=end-start+1
        dest=cache/str(i)
        if dest.exists() and dest.stat().st_size==n:return n
        for attempt in range(6):
            try:
                req=urllib.request.Request(url,headers={'Range':f'bytes={start}-{end}','Accept-Encoding':'identity','User-Agent':'Grass/1.0'})
                with urllib.request.urlopen(req,timeout=50) as r:
                    if (r.status!=206 or r.headers.get('Content-Range','').lower()!=f'bytes {start}-{end}/{size}') and not (r.status==200 and size==n):raise IOError('bad range')
                    buf=r.read(n+1)
                    if len(buf)!=n:raise IOError('partial')
                dest.write_bytes(buf);return n
            except Exception as e:
                if attempt==5:raise
                time.sleep(1+attempt)
    total=(size+BLOCK-1)//BLOCK;done=0
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        for task in cf.as_completed([pool.submit(part,i) for i in range(total)]):
            done+=task.result();report(done,size)
    tmp=cache/'combined.tmp'
    with tmp.open('wb') as f:
        for i in range(total):
            f.write((cache/str(i)).read_bytes())
    valid=sha(tmp)==digest
    if valid:tmp.replace(path)
    else:tmp.unlink()
    for i in range(total):(cache/str(i)).unlink(missing_ok=True)
    if not valid:raise ValueError('SHA256 failed')

def install():
    ROOT.mkdir(exist_ok=True,parents=True)
    if shutil.disk_usage(ROOT).free<10*1024**3:raise OSError('need 7 GiB free')
    with urllib.request.urlopen(PREFIX+'manifests/2b',timeout=30) as r:raw=r.read(64000)
    manifest=json.loads(raw)
    if manifest['layers'][0]['digest']!='sha256:'+MODEL_HASH:raise ValueError('model changed')
    counts=[0,0];lock=threading.Lock()
    def progress(index,n,total):
        with lock:
            counts[index]=n;print('download',sum(counts),ZIP[1]+1889496384,flush=True)
    def model():
        for layer in manifest['layers']+[manifest['config']]:
            d=layer['digest'];h=d[7:]
            if not re.fullmatch('sha256:[0-9a-f]{64}',d) or not 0<layer['size']<=1889496384:raise ValueError('bad layer')
            fetch(PREFIX+'blobs/'+d,layer['size'],h,ROOT/'models/blobs'/('sha256-'+h),lambda n,t:progress(0,n,t) if t>BLOCK else None)
        MAN.parent.mkdir(parents=True,exist_ok=True);MAN.write_bytes(raw)
    def runtime():
        if BIN.is_file() and (ROOT/'verified').is_file() and sha(BIN)==(ROOT/'verified').read_text('ascii'):progress(1,ZIP[1],ZIP[1]);return
        archive=ROOT/'download/ollama.zip';fetch(*ZIP,archive,lambda n,t:progress(1,n,t))
        with zipfile.ZipFile(archive) as f:f.extractall(BIN.parent)
        if not BIN.is_file():raise OSError('Missing Ollama')
        (ROOT/'verified').write_text(sha(BIN),encoding='ascii');archive.unlink()
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        jobs=[pool.submit(fn) for fn in (model,runtime)]
        for j in jobs:j.result()
    print('installed',flush=True)
if __name__=='__main__':install()
