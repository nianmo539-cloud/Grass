"""Resolve application names against the local Windows shell, never a generated command."""
import asyncio, ctypes as C, json, os, re, shutil, subprocess, time, unicodedata, winreg
from dataclasses import dataclass
from pathlib import Path
from ctypes import wintypes as W
from skydive_agent.actions.windows_executor import WINDOWS_APP_ALIASES as ALIASES
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.types import ActionResult
import game_input as keys

HELPER=Path(__file__).resolve().parents[1]/'StartApps.exe'
PACKAGED=re.compile(r'[A-Za-z0-9.-]+_[a-zA-Z0-9]{13}![a-zA-Z0-9.-]+')
_cache=None
START_SEARCH_NOTE='已按 Win，应用还没打开。先确认开始菜单可见，再搜索应用名称并核对结果；不要运行命令或直接回车。'
# Alias groups describe app identities, not user instructions or task workflows.
GROUPS=(('mspaint','paint','microsoft paint','ms paint','画图','画图工具'),
        ('calc','calculator','windowscalculator','计算器'),('notepad','windowsnotepad','记事本'),
        ('afterfx','ae','after effects','adobe after effects'),('ps','photoshop','adobe photoshop'),
        ('powerpnt','ppt','powerpoint','microsoft powerpoint'),('winword','word','microsoft word'),
        ('excel','microsoft excel'),('wechat','weixin','微信'))

def norm(s):
    return ''.join(unicodedata.normalize('NFKC',s).casefold().removesuffix('.exe').split())

def names(query):
    values={norm(query),norm(ALIASES.get(query.casefold(),query))}
    for group in GROUPS:
        aliases={norm(v) for v in group}
        if aliases & values:values.update(aliases)
    return values

@dataclass(frozen=True)
class App:
    label:str
    target:str
    package:bool=False
    source:str='开始菜单'

async def catalog():
    global _cache
    if _cache and time.monotonic()-_cache[0]<45:return _cache[1]
    proc=await asyncio.create_subprocess_exec(str(HELPER),stdin=subprocess.DEVNULL,stdout=asyncio.subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        data,_=await asyncio.wait_for(proc.communicate(),6)
        if proc.returncode:raise OSError('inventory unavailable')
        rows=json.loads(data);_cache=(time.monotonic(),rows);return rows
    finally:
        if proc.returncode is None:
            try:proc.kill()
            except ProcessLookupError:pass
            await proc.wait()

def local_exe(path):
    return re.match(r'^[a-zA-Z]:[\\/]',path) and path.lower().endswith('.exe') and os.path.isfile(path)

def match(query,rows):
    wanted=names(query); hits={}
    for label,identity,path in rows:
        packaged=bool(PACKAGED.fullmatch(identity))
        if not packaged and not path:path=identity
        product=identity.split('_',1)[0].rsplit('.',1)[-1] if packaged else Path(path).stem
        display=norm(label)
        if display==norm(query):rank=4
        elif display in wanted:rank=3
        elif norm(product) in wanted:rank=2
        elif re.sub(r'20\d\d$','',display) in wanted:rank=1
        else:continue
        if not packaged and not local_exe(path):continue
        app=App(label,identity if packaged else path,packaged)
        key=app.target.casefold()
        if key not in hits or rank>hits[key][0]:hits[key]=(rank,app)
    best=max((v[0] for v in hits.values()),default=0)
    return [a for score,a in hits.values() if score==best]

def fallback(query):
    # Exact executable names and exact shortcuts only. Never blindly choose a substring match.
    raw=ALIASES.get(query.casefold(),query)
    exe=raw if raw.lower().endswith('.exe') else raw+'.exe'
    if not re.fullmatch(r'[\w. +()-]+',exe):return None
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive,r'Software\Microsoft\Windows\CurrentVersion\App Paths'+'\\'+exe) as k:
                path=winreg.QueryValueEx(k,'')[0].strip('"')
            if local_exe(path):return App(query,path,False,'应用注册表')
        except OSError:pass
    path=shutil.which(exe)
    if path and local_exe(path):return App(query,path,False,'系统路径')
    roots=[Path(os.environ[k])/'Microsoft/Windows/Start Menu/Programs' for k in ('APPDATA','PROGRAMDATA') if k in os.environ]
    roots.append(Path.home()/'Desktop')
    targets=set();wanted=names(query)
    for root in roots:
        try:
            for file in root.rglob('*.lnk'):
                if norm(file.stem) in wanted and file.is_file():targets.add(str(file))
        except OSError:continue
    if len(targets)==1:return App(query,targets.pop(),False,'快捷方式')
    return None

async def resolve(query):
    try:choices=match(query,await catalog())
    except (OSError,ValueError,TimeoutError):choices=[]
    if choices:return choices
    alt=await asyncio.to_thread(fallback,query)
    return [alt] if alt else []

_kernel=C.WinDLL('kernel32',use_last_error=True)
def _fn(name,restype,*types):
    fn=getattr(_kernel,name);fn.argtypes=types;fn.restype=restype;return fn
_open=_fn('OpenProcess',W.HANDLE,W.DWORD,W.BOOL,W.DWORD)
_close=_fn('CloseHandle',W.BOOL,W.HANDLE)
_getid=_fn('GetApplicationUserModelId',W.LONG,W.HANDLE,C.POINTER(W.DWORD),W.LPWSTR)
_image=_fn('QueryFullProcessImageNameW',W.BOOL,W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD))

def foreground(app):
    try:hwnd,pid=keys.focus()
    except keys.InputError:return False
    handle=_open(0x1000,False,pid)
    if not handle:return False
    try:
        length=W.DWORD(1024);buf=C.create_unicode_buffer(length.value)
        if app.package:
            ok=_getid(handle,C.byref(length),buf)==0
        else:ok=_image(handle,0,buf,C.byref(length))
        return bool(ok and buf.value.casefold()==app.target.casefold() and keys._foreground()==hwnd)
    finally:_close(handle)

def launch(app):
    if app.package:
        if not PACKAGED.fullmatch(app.target):raise ValueError('invalid app id')
        os.startfile('shell:AppsFolder\\'+app.target)
    else:os.startfile(app.target)

async def execute(gate,cmd,frame):
    start=time.monotonic()
    query=str(cmd.args.get('text','')).strip().strip('"').strip("'")
    def result(ok,reason=None):
        if not ok and gate.active:gate.session.out('tool_error',text=reason)
        return ActionResult(cmd,ok,reason,(time.monotonic()-start)*1000)
    if not query or not query.isprintable() or len(query)>160 or any(c in query for c in '&|<>^;`"'):
        return result(False,'请提供单个应用名，不要附加命令或启动参数。')
    # Preserve explicit paths and settings deep links; do not type these into search.
    if ':' in ALIASES.get(query.casefold(),query) or any(c in query for c in '/\\'):
        if not await gate.authorize('打开指定目标：'+query):return result(False,'Cancelled')
        status=await gate.inner.execute(cmd,frame)
        if not status.ok:return result(False,'无法打开指定目标，请检查路径或系统设置入口。')
        return status
    gate.session.out('action',text='正在查找 Windows 应用 · '+query)
    choices=await resolve(query)
    if not gate.active:return result(False,'Cancelled')
    if len(choices)>1:
        return result(False,'找到多个匹配的应用：'+'、'.join(a.label for a in choices[:5])+'。请确认版本，不要猜选。')
    if choices:
        app=choices[0]
        if foreground(app):
            gate.session.out('action',text='已在前台 · '+app.label+'，正在核对画面')
            return result(True)
        if not await gate.authorize(f'打开应用：{app.label}（{app.source}）\n{app.target}',f'{app.source}已找到 · {app.label}，正在打开…'):
            return result(False,'Cancelled')
        try:launch(app)
        except OSError as exc:
            if exc.winerror in (5,740,1223):return result(False,'Windows 拒绝或取消启动，已停止尝试。')
        else:
            # Avoid double-launching slow apps. The next model turn must inspect a fresh frame.
            for _ in range(32 if not app.target.lower().endswith('.lnk') else 5):
                await asyncio.sleep(.12)
                if not gate.active:return result(False,'Cancelled')
                if foreground(app):
                    gate.session.out('action',text='已确认前台窗口 · '+app.label+'，继续检查画面')
                    return result(True)
            return result(False,'已提交启动请求，但尚未确认前台窗口。先查看新画面或任务栏，不要重复启动或盲点。')
    # On a genuine miss open Start once. Only the following visual turn can choose a result.
    if time.monotonic()-gate.last_start_search<12:
        return result(False,'请查看刚才的开始菜单和搜索结果，不要重复打开或执行命令。')
    if not await gate.authorize('没有直接找到 '+query+' 的可用入口。按一次 Win 打开开始菜单，核对画面后再搜索。','改用 Windows 开始菜单查找 · '+query):return result(False,'Cancelled')
    if any(keys._state(v)&0x8000 for v in (16,17,18,27,91,92)):
        return result(False,'有组合键正被按住，未打开开始菜单。')
    gate.last_start_search=time.monotonic()
    res=await gate.inner.execute(parse_action_line('press win'),frame)
    if not res.ok:return result(False,'未能打开开始菜单，请检查键盘输入权限。')
    await asyncio.sleep(.42)
    msg=START_SEARCH_NOTE
    if gate.active:gate.session.out('action',text='正在核对开始菜单…')
    return ActionResult(cmd,False,msg,(time.monotonic()-start)*1000)
