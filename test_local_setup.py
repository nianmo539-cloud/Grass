"""No real downloader, server, screen or account."""
from pathlib import Path
import sys,hashlib,io,tempfile,asyncio
from unittest.mock import patch
app=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent/'dist/Grass'
sys.path.insert(0,str(app/'engine'))
import managed,local_setup as setup
raw=b'synthetic-file-only'
digest=hashlib.sha256(raw).hexdigest()
seen=[]
def fake(req,timeout):
    a,b=map(int,req.headers['Range'][6:].split('-'));seen.append(a)
    r=io.BytesIO(raw[a:b+1]);r.status=206;r.headers={'Content-Range':f'bytes {a}-{b}/{len(raw)}'};return r
with tempfile.TemporaryDirectory() as temp,patch.object(setup,'ROOT',Path(temp)),patch.object(setup,'BLOCK',5),patch.object(setup.urllib.request,'urlopen',fake):
    folder=setup.ROOT/'download'/digest;folder.mkdir(parents=True)
    (folder/'0').write_bytes(raw[:5]);dest=setup.ROOT/'payload'
    args=('https://example.invalid',len(raw),digest,dest,lambda *_:None)
    setup.fetch(*args);assert dest.read_bytes()==raw and sorted(seen)==[5,10,15]
    setup.fetch(*args);assert len(seen)==3
    dest.unlink();(folder/'0').write_bytes(b'wrong')
    try:setup.fetch(*args)
    except ValueError:pass
    else:raise AssertionError('wrong digest accepted')
    assert not dest.exists();setup.fetch(*args);assert dest.read_bytes()==raw
    print('PASS: partial reuse, digest verification, corrupt data discarded and retry')
async def test():
    service=managed.Service(lambda *a,**k:None)
    assert service.managed(dict(url=setup.URL+'/v1',model=setup.MODEL))
    assert not service.managed(dict(url='http://localhost:11434/v1',model=setup.MODEL))
    with patch.object(service,'ready',return_value=False),patch.object(asyncio,'create_subprocess_exec') as launch:
        try:await service.ensure()
        except ValueError:pass
        else:raise AssertionError('missing deployment')
        launch.assert_not_called()
    print('PASS: no implicit model download on chat')
asyncio.run(test())
