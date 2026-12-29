"""Foreground-only Windows keyboard input. No drivers, global hooks or background messages."""
import asyncio,ctypes,os,time
from ctypes import wintypes as wt
from skydive_agent.actions import windows_executor as win

OWN_PIDS=(os.getppid(),os.getpid())
U=ctypes.WinDLL('user32',use_last_error=True)
def api(name,result,*types):
    fn=getattr(U,name);fn.restype=result;fn.argtypes=types;return fn
_foreground=api('GetForegroundWindow',wt.HWND)
_window_thread=api('GetWindowThreadProcessId',wt.DWORD,wt.HWND,ctypes.POINTER(wt.DWORD))
_layout=api('GetKeyboardLayout',wt.HANDLE,wt.DWORD)
_map=api('MapVirtualKeyExW',wt.UINT,wt.UINT,wt.UINT,wt.HANDLE)
_state=api('GetAsyncKeyState',ctypes.c_short,ctypes.c_int)
EXTRA={'lshift':160,'rshift':161,'lctrl':162,'rctrl':163,'lalt':164,'ralt':165,**{'num'+str(i):96+i for i in range(10)}}
ALIASES={'空格':'space','空格键':'space','换行':'enter','回车':'enter','上':'up','下':'down','左':'left','右':'right','方向上':'up','方向下':'down','方向左':'left','方向右':'right','向上':'up','向下':'down','向左':'left','向右':'right','左shift':'lshift','右shift':'rshift','左ctrl':'lctrl','右ctrl':'rctrl'}
class InputError(Exception):pass

def focus():
    h=int(_foreground() or 0); pid=wt.DWORD();tid=_window_thread(h,ctypes.byref(pid)) if h else 0
    if not tid or not pid.value: raise InputError('没有可用的前台窗口，请先切回目标应用。')
    if pid.value in OWN_PIDS:raise InputError('焦点仍在 Grass，未发送。请先选定游戏窗口或切回目标。')
    return (h,pid.value)

def require(target):
    actual=focus()
    if target and actual!=target:raise InputError('目标不在前台，已停止按键。请切回选定窗口。')
    return actual

def interpret(args,game=False):
    if set(args)-{'key','keys','ms','duration_ms'} or ('keys' in args and 'key' in args) or ('ms' in args and 'duration_ms' in args):raise InputError('按键参数不明确，未发送。')
    raw=args.get('keys',args.get('key',[]))
    if isinstance(raw,str):raw=raw.split('+')
    if not isinstance(raw,list) or not 1<=len(raw)<=5:raise InputError('请提供一个按键或组合键。')
    keys=[];vks=[]
    for key in raw:
        if not isinstance(key,str):raise InputError('按键名必须是文字。')
        k=key.lower().strip();k=ALIASES.get(k,k)
        vk=EXTRA.get(k) or win.resolve_windows_vk(k,in_combo=len(raw)>1)
        if not vk or vk in vks:raise InputError('无法识别或重复的按键，未发送组合键。')
        keys.append(k);vks.append(vk)
    ms=args.get('ms',args.get('duration_ms',110 if game else 45))
    if not isinstance(ms,(int,float)) or isinstance(ms,bool) or not 20<=ms<=10000:raise InputError('单次按键时长应为 20–10000 毫秒。')
    return '+'.join(keys).upper(),vks,int(ms)

class Keyboard:
    def __init__(self):self.driver=win.WindowsExecutor()
    def event(self,vk,hwnd,scan,up=False):
        event=self.driver._vk_input(vk,up=up)
        if vk in (163,165):event.u.ki.dwFlags|=win.KEYEVENTF_EXTENDEDKEY
        if scan:
            code=_map(vk,4,_layout(_window_thread(hwnd,None))) # MAPVK_VK_TO_VSC_EX
            if not (code&255) or (code>>8) not in (0,0xe0):raise InputError('该键无法映射扫描码，请改用虚拟键。')
            event.u.ki.wVk=0;event.u.ki.wScan=code&255;event.u.ki.dwFlags|=8
            if code>>8==0xe0:event.u.ki.dwFlags|=win.KEYEVENTF_EXTENDEDKEY
        return event
    async def send(self,vks,ms,target,scan,active):
        target=require(target)
        ok,_=win.check_windows_uipi_target()
        if not ok:raise InputError('目标权限比 Grass 高，Windows 不允许输入。请让目标以普通权限运行。')
        # Validate the entire chord before sending any events. Never release a pre-held user key.
        if any(_state(k)&0x8000 for k in set(vks+[16,17,18,91,92])):raise InputError('请先松开正在按住的键，再试一次。')
        pairs=[(self.event(k,target[0],scan),self.event(k,target[0],scan,True)) for k in vks]
        release=[]
        try:
            for down,up in pairs:
                if not active() or (27 not in vks and _state(27)&0x8000):raise InputError('按键已停止。')
                require(target);self.driver._send_inputs([down]);release.append(up)
            end=time.monotonic()+ms/1000
            while True:
                if not active() or (27 not in vks and _state(27)&0x8000):raise InputError('已停止并松开按键。')
                require(target)
                left=end-time.monotonic()
                if left<=0:break
                await asyncio.sleep(min(.016,left))
        except (OSError,RuntimeError) as e:
            raise InputError('Windows 未接受按键，请检查目标窗口和权限。') from e
        finally:
            failed=False
            for up in reversed(release):
                try:self.driver._send_inputs([up])
                except Exception:failed=True
            if failed:raise InputError('未能确认松键，请手动按下再松开该键。')
