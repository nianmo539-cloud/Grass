"""No desktop access: replace every OS and remote boundary before creating a session."""
import sys, tempfile, io, json, asyncio, os
from unittest.mock import patch, AsyncMock
from pathlib import Path
folder=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent/'dist/Grass'
sys.path.insert(0,str(folder/'engine'))
import host
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.api.skydive_session import GlobalEscMonitor
from skydive_agent.actions.windows_executor import WindowsExecutor
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.types import ScreenFrame,ActionResult
from PIL import Image

class SimLLM:
    last_usage={};last_ttft_ms=1;calls=0;reflections=0
    async def stream_fast_action(self,messages):
        self.calls+=1
        assert '换个位置看看' in str(messages) and 'image_url' in str(messages)
        yield 'move 80 45\nsay "定位验证"\ndone "ok"\n'
    async def reflect_low_thinking(self,messages):
        self.reflections+=1
        return LLMCallResult(content=json.dumps(dict(task_completed=True,should_continue=False,next_action_plan='')))
    async def aclose(self):pass

async def until(fn):
    for _ in range(350):
        if fn(): return
        await asyncio.sleep(.02)
    raise AssertionError('check timed out')

async def test(home):
    stream=io.BytesIO();Image.new('RGB',(320,180),(20,33,43)).save(stream,format='JPEG')
    frame=ScreenFrame(stream.getvalue(),320,180,seq=1,display_bounds=(-1920,0,1920,1080))
    recorded=[]; events=[]
    def out(kind,**data):events.append((kind,data))
    async def record(self,cmd,f):
        if cmd.verb!='done': recorded.append(cmd.verb)
        return ActionResult(cmd,True)
    cfg=dict(type='configure',url='http://127.0.0.1:8001/v1',model='mock-vision',access='ask',key='',remember=True,watch=False)
    pilot=host.Pilot(home,out)
    with patch.object(host.DesktopSession,'_capture_local_target',return_value=frame) as capture, patch.object(GlobalEscMonitor,'start',return_value=False), patch('skydive_agent.agent.runtime.UnifiedDualModeLLM',return_value=SimLLM()) as llm, patch.object(WindowsExecutor,'execute',record),patch.object(host.Audio,'start',new_callable=AsyncMock) as mic:
        await pilot.handle(cfg)
        assert not pilot.session and not capture.called and not mic.called
        print('PASS: no device startup on configure')
        await pilot.handle({'type':'text','text':'换个位置看看'})
        await until(lambda: any(k=='approval' for k,d in events))
        s=pilot.session
        assert s.runtime.executor is s._wire_executor is s.gate
        assert s.runtime.cfg.agent.device_target=='windows' and not s.runtime.cfg.agent.dry_run
        assert not recorded and not s.live_on
        await pilot.handle(dict(type='approval',id='wrong',allow=True))
        await asyncio.sleep(.02);assert not recorded
        key=next(iter(s.gate.pending))
        await pilot.handle(dict(type='approval',id=key,allow=True))
        await until(lambda: s.runtime.is_idle and recorded)
        assert recorded==['move'],recorded
        assert any(k=='cursor' and d['x']<0 for k,d in events)
        assert ('reply',{'text':'定位验证'}) in events,events
        await until(lambda:('remember',{'text':'换个位置看看'}) in events)
        from types import SimpleNamespace
        await s._on_runtime_event(SimpleNamespace(type='reflection.json',data={'decision':{'next_action_plan':'检查窗口','task_completed':False,'should_continue':True}}))
        assert ('plan',{'text':'下一步 · 检查窗口'}) in events
        print('PASS: completed title recorded and plan update visible')
        assert llm.return_value.reflections and capture.call_count>1
        print('PASS: synthetic frame + text -> upstream model loop -> one-time approval -> Windows executor mock -> fresh screen -> reflection')
        task=asyncio.create_task(s.gate.run_safe_bash('example-only',cwd=home))
        await until(lambda:s.gate.pending)
        await pilot.handle(dict(type='approval',id=next(iter(s.gate.pending)),allow=False))
        result=await task
        assert result.blocked
        await until(lambda: not s.gate.active)
        await pilot.handle(dict(type='stop'));assert pilot.session is None and not mic.called
        print('PASS: denied slow tool never ran; session stopped')
        await pilot.handle(dict(cfg,access='full'))
        s=await pilot.ensure_session()
        assert (await s.gate.execute(parse_action_line('move 10 92'),frame)).ok
        assert recorded==['move','move'] and not s.gate.pending
        assert s._ensure_realtime_bridge()._execute_action.__self__ is s.gate
        await pilot.handle(dict(type='stop'))
        assert not (await s.gate.execute(parse_action_line('move 40 40'),frame)).ok
        print('PASS: full access, realtime gate, stop revocation')
        await pilot.handle(cfg)
        s=await pilot.ensure_session()
        task=asyncio.create_task(s.gate.execute(parse_action_line('click 30 50'),frame))
        await until(lambda:s.gate.pending)
        await pilot.handle(dict(type='stop'))
        assert not (await task).ok and len(recorded)==2
        print('PASS: stop during approval blocks a pending click')
        for key in ['invalid','ask','',None]:
            assert not host.Gate(None,None,key).full
        assert not any('MiniSkydive' in str(x) for x in home.rglob('*'))
        print('PASS: isolation, default deny')

with tempfile.TemporaryDirectory() as d:asyncio.run(test(Path(d)))

