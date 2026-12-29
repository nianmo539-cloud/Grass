"""Optional private Ollama backend. No auto-install, registration or external listener."""
import asyncio,os,subprocess,sys,socket,time,json
from pathlib import Path
import httpx
import local_setup as pkg

class Service:
    def __init__(self,out):
        self.out=out;self.proc=None;self.install_task=None;self.lock=asyncio.Lock()
    @staticmethod
    def managed(p):return p.get('url','').rstrip('/')==pkg.URL+'/v1' and p.get('model')==pkg.MODEL
    @staticmethod
    def ready():return pkg.MAN.is_file() and pkg.BIN.is_file() and (pkg.ROOT/'verified').is_file()
    async def ensure(self):
        async with self.lock:
            if self.proc and self.proc.returncode is None:return
            if not self.ready():raise ValueError('请在设置中点击「安装 / 启动」完成本地模型部署。')
            if await asyncio.to_thread(pkg.sha,pkg.BIN)!=(pkg.ROOT/'verified').read_text('ascii'):
                raise ValueError('请重新校验本地推理运行时。')
            try:
                with socket.socket() as sock:sock.bind(('127.0.0.1',pkg.PORT))
            except OSError:raise ValueError('请先关闭占用本地模型端口 17543 的应用。')
            env=dict(os.environ,OLLAMA_MODELS=str(pkg.ROOT/'models'),OLLAMA_HOST=pkg.URL,OLLAMA_NO_CLOUD='1',OLLAMA_CONTEXT_LENGTH='16384',OLLAMA_NUM_PARALLEL='1',OLLAMA_KEEP_ALIVE='3m',OLLAMA_MAX_LOADED_MODELS='1')
            self.proc=await asyncio.create_subprocess_exec(str(pkg.BIN),'serve',cwd=pkg.BIN.parent,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            async with httpx.AsyncClient(timeout=1,trust_env=False) as client:
                for _ in range(50):
                    await asyncio.sleep(.16)
                    if self.proc.returncode is not None:break
                    try:
                        response=await client.get(pkg.URL+'/api/tags')
                        if any((x.get('model') or x.get('name'))==pkg.MODEL for x in response.json().get('models',[])):return
                    except (httpx.HTTPError,ValueError):pass
            await self.close()
            raise ValueError('请检查本地模型文件，服务未就绪。')
    async def install(self):
        downloader=None;previous=self.proc
        try:
            if not self.ready():
                self.out('setup',text='正在下载本地引擎和视觉模型，可停止后续传…')
                downloader=await asyncio.create_subprocess_exec(sys.executable,'-I','-B','-u',str(Path(pkg.__file__).resolve()),stdin=subprocess.DEVNULL,stdout=asyncio.subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                last=-1
                while raw:=await downloader.stdout.readline():
                    if raw.startswith(b'download '):
                        _,n,total=raw.split();pct=100*int(n)//int(total)
                        if pct!=last:self.out('setup',text=f'本地组件 {pct}% · 校验通过后自动启用');last=pct
                if await downloader.wait():raise OSError('installer')
            self.out('setup',text='正在启动本机视觉服务…')
            await self.ensure()
            self.out('installed',text='本机服务就绪。可先验图，再保存。',on=True)
        except asyncio.CancelledError:
            if self.proc is not previous:await self.close()
            if downloader and downloader.returncode is None:
                try:downloader.kill();await downloader.wait()
                except ProcessLookupError:pass
            self.out('installed',text='已取消。再次安装会复用已下载的分块。',on=False)
            raise
        except Exception as e:
            self.out('installed',text=str(e) if str(e).startswith('请') else '部署未完成。检查网络、剩余空间和运行权限后重试。',on=False)
    def begin(self):
        if self.install_task is None or self.install_task.done():self.install_task=asyncio.create_task(self.install())
    async def cancel(self):
        if self.install_task and not self.install_task.done():
            self.install_task.cancel();await asyncio.gather(self.install_task,return_exceptions=True)
    async def close(self):
        proc,self.proc=self.proc,None
        if proc and proc.returncode is None:
            try:proc.terminate();await proc.wait()
            except ProcessLookupError:pass
