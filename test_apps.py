"""No real key presses, app launches, cloud calls, or screenshots."""
import sys, tempfile, io, json, asyncio
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch,Mock,AsyncMock
app=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent/'dist/Grass'
sys.path.insert(0,str(app/'engine'))
import host,windows_apps as apps
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.api.skydive_session import GlobalEscMonitor
from PIL import Image

paint='Microsoft.Paint_8wekyb3d8bbwe!App'
row=['画图',paint,'']
for name in ['paint','画图','MS Paint','mspaint.exe']:
    assert apps.match(name,[['Paint Studio','Example.Studio_8wekyb3d8bbwe!App',''],row])==[apps.App('画图',paint,True)]
assert not apps.match('Paint',[['Paint Setup',paint.replace('Paint','Setup'),'']])
assert len(apps.match('画图',[row,['画图','Test.Other_8wekyb3d8bbwe!App','']]))==2
assert not apps.match('画图',[['画图','shell:other','']])
print('PASS: localized package, exact aliases, ambiguous match, no substring launch')

class Model:
    last_usage={};last_ttft_ms=1
    def __init__(self,missing):self.turn=0;self.missing=missing
    async def stream_fast_action(self,messages):
        self.turn+=1
        if self.turn==1:
            assert 'search Windows installed apps' in str(messages)
            yield 'open_app "Paint"\nclick 15 20 left\ndone "wrong"\n'
        elif self.turn==2:
            if self.missing:
                assert '开始菜单' in str(messages)
                yield 'type "画图"\ndone "ok"\n'
            else:yield 'stroke 120 90 140 110 150 88\ndone "ok"\n'
        else:raise AssertionError('unexpected repetition')
    async def reflect_low_thinking(self,messages):
        plan=('run_bash bad_command' if self.missing else '检查画布后继续绘图') if self.turn==1 else ''
        return LLMCallResult(content=json.dumps(dict(task_completed=not plan,should_continue=bool(plan),next_action_plan=plan)))
    async def aclose(self):pass

async def test(home,missing):
    events=[];calls=[];model=Model(missing)
    pilot=host.Pilot(home,lambda kind,**kw:events.append((kind,kw)))
    img=io.BytesIO();Image.new('RGB',(320,180)).save(img,format='JPEG')
    frame=host.ScreenFrame(img.getvalue(),320,180,seq=1,display_bounds=(0,0,320,180))
    async def record(self,cmd,f):
        if cmd.verb!='done':calls.append(cmd.verb)
        return host.ActionResult(cmd,True)
    with ExitStack() as m:
        m.enter_context(patch.object(host.DesktopSession,'_capture_local_target',return_value=frame))
        m.enter_context(patch.object(GlobalEscMonitor,'start',return_value=False))
        m.enter_context(patch('skydive_agent.agent.runtime.UnifiedDualModeLLM',return_value=model))
        m.enter_context(patch.object(host.WindowsExecutor,'execute',record))
        m.enter_context(patch.object(apps,'catalog',AsyncMock(return_value=[] if missing else [row])))
        m.enter_context(patch.object(apps,'fallback',return_value=None))
        m.enter_context(patch.object(apps,'foreground',side_effect=[False,True]))
        m.enter_context(patch.object(apps.keys,'_state',return_value=0))
        launch=m.enter_context(patch.object(apps,'launch'))
        shell=m.enter_context(patch.object(host,'run_safe_bash',side_effect=AssertionError('unexpected shell')))
        await pilot.handle(dict(type='configure',url='http://127.0.0.1:8001/v1',model='mock',access='full'))
        await pilot.handle(dict(type='text',text='打开画图并绘图'))
        await pilot.submit
        await asyncio.wait_for(pilot.session.runtime._active_task,10)
        await pilot.handle(dict(type='stop'))
        shell.assert_not_called()
        assert model.turn==2 and calls==(['press','type'] if missing else ['stroke']),(calls,events)
        assert launch.call_count==int(not missing)
        print('PASS: stale command discarded; fresh frame ->',calls,'no shell')

async def approvals():
    with patch.object(apps,'resolve',AsyncMock(return_value=[apps.App('画图',paint,True)])),patch.object(apps,'foreground',return_value=False),patch.object(apps,'launch') as launch:
        gate=host.Gate(Mock(),AsyncMock(),'ask');cmd=host.parse_action_line('open_app "Paint"')
        job=asyncio.create_task(gate.execute(cmd,None));await asyncio.sleep(.02)
        assert gate.pending;gate.revoke();assert not (await job).ok;launch.assert_not_called()
        gate=host.Gate(Mock(),AsyncMock(),'full');gate.game=((1,1),True)
        assert not (await gate.execute(cmd,None)).ok;launch.assert_not_called()
        print('PASS: approval cancellation and game binding prevent launch')

with tempfile.TemporaryDirectory() as d:
    asyncio.run(approvals())
    for missing in (False,True):asyncio.run(test(Path(d)/str(missing),missing))
