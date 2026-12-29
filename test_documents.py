"""Reproduce the mixed PowerShell plan with a fake model, real DOCX writer and isolated folder."""
from pathlib import Path
from unittest.mock import patch, AsyncMock
import asyncio,io,json,sys,tempfile,zipfile
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent/'dist/Grass'
sys.path.insert(0,str(root/'engine'))
import host, desktop_tools as tools
from skydive_agent.llm.client import LLMCallResult
from skydive_agent.api.skydive_session import GlobalEscMonitor
from PIL import Image

mixed='powershell -NoProfile -Command "$w = New-Object -ComObject Word.Application; $w.Visible = $false; $d = $w.Documents.Add(); $w.Quit()" — then verify the file exists on Desktop and say "已在桌面创建" and done'
class Sim:
    last_usage={}; last_ttft_ms=1; rounds=0
    async def stream_fast_action(self,messages):
        assert 'create_docx' in str(messages[0]); yield 'escalate "create Word document"\n'
    async def reflect_low_thinking(self,messages):
        self.rounds+=1
        if self.rounds==1: plan='run_bash '+mixed
        elif self.rounds==2:
            assert '说明文字' in str(messages[-1]),'missing syntax feedback'
            plan='create_docx'
        elif self.rounds==3:
            assert '已在桌面创建并验证' in str(messages[-1]),'missing success feedback'
            plan='create_docx {}'
        else: plan=''
        return LLMCallResult(content=json.dumps(dict(task_completed=not plan,should_continue=bool(plan),next_action_plan=plan)))
    async def aclose(self):pass

async def test(work):
    dest=work/'带空格 测试';dest.mkdir()
    for n in ('../outside','C:\\outside','\\\\share\\test','NUL','doc:t','a?','..','\u202efake'):
        try: tools.parse_docx(json.dumps({'name':n}))
        except ValueError: continue
        raise AssertionError(n)
    assert tools.invalid_shell(mixed) and tools.invalid_shell(mixed.split(' —')[0])
    assert not tools.invalid_shell('powershell -Command "Write-Output \'x — then verify\'"')
    assert tools.invalid_shell('pwsh -c "Write-Output 1" — then say "done"')
    original=dest/'新建文档.docx'; original.write_bytes(b'existing')
    stream=io.BytesIO();Image.new('RGB',(32,18),(0,30,50)).save(stream,format='JPEG')
    frame=host.ScreenFrame(stream.getvalue(),32,18,seq=1,display_bounds=(0,0,32,18))
    events=[]
    def out(k,**kw):events.append((k,kw))
    pilot=host.Pilot(work/'temp',out); model=Sim()
    with patch.object(host.DesktopSession,'_capture_local_target',return_value=frame),patch.object(GlobalEscMonitor,'start',return_value=False),patch('skydive_agent.agent.runtime.UnifiedDualModeLLM',return_value=model),patch.object(host.WindowsExecutor,'execute',new_callable=AsyncMock) as desktop_action,patch.object(tools,'desktop',return_value=dest),patch.object(host,'run_safe_bash',new_callable=AsyncMock) as shell:
        await pilot.handle(dict(type='configure',url='http://localhost:9000/v1',model='mock',access='ask'))
        s=await pilot.ensure_session()
        await pilot.handle(dict(type='text',text='在桌面上新建一个word文档。'))
        await pilot.submit
        task=s.runtime._active_task
        for i in range(200):
            if s.gate.pending or task.done():break
            await asyncio.sleep(.015)
        assert s.gate.pending,(events,task.result() if task.done() else 'timeout')
        assert len(list(dest.iterdir()))==1 and not shell.called
        approval=next(d for k,d in events if k=='approval')
        assert '新建文档.docx' in approval['text'] and 'powershell' not in approval['text']
        await pilot.handle(dict(type='approval',id=approval['id'],allow=True))
        result=await asyncio.wait_for(task,6)
        assert result['status']=='completed' and model.rounds==4,(events,result)
        assert len([1 for k,d in events if k=='tool_result'])==1
        assert original.read_bytes()==b'existing' and len(list(dest.iterdir()))==2
        with zipfile.ZipFile(dest/'新建文档 (2).docx') as z:assert not z.testzip()
        assert not shell.called and not desktop_action.called
        print('PASS: mixed command rejected -> replanning -> one approval -> verified DOCX; no shell, overwrite or duplicate')
        s.gate.full=True
        with patch.object(tools,'write_docx',side_effect=PermissionError):
            denied=await s.gate.run_safe_bash('create_docx {"name":"测试"}')
            assert denied.exit_code and '写入权限' in denied.stderr
        t=await s.gate.run_safe_bash('create_docx {"name":"../x"}')
        assert t.exit_code and not shell.called
        shell.return_value=host.BashExecResult('sample',1,'','',1)
        await s.gate.run_safe_bash('sample')
        assert events[-1][0]=='tool_error' and '退出码' in events[-1][1]['text']
        s.gate.full=False
        pending=asyncio.create_task(s.gate.run_safe_bash('create_docx'))
        await asyncio.sleep(.01); assert s.gate.pending
        s.gate.revoke();assert (await pending).blocked
        assert len(list(dest.iterdir()))==2
        await pilot.close_session()
        print('PASS: path validation, access denied, nonzero exit feedback, cancellation without writes')
with tempfile.TemporaryDirectory() as tmp: asyncio.run(test(Path(tmp)))
