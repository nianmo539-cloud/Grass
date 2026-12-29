from pathlib import Path
import asyncio,sys,tempfile,json,io
from unittest.mock import patch, AsyncMock
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent/'dist/Grass'
sys.path.insert(0,str(root/'engine'))
import host,httpx
from PIL import Image
from skydive_agent.api.skydive_session import GlobalEscMonitor
from skydive_agent.audio.asr import LocalSenseVoiceASR
from skydive_agent.actions import windows_executor as win

from skydive_agent.agent.prompts import build_system_prompt
from skydive_agent.llm.realtime_bridge import build_realtime_system_prompt
for prompt in (build_system_prompt('windows'), build_realtime_system_prompt()):
    assert prompt.startswith('You are Grass.') and 'MiniSkydive' not in prompt and 'LumaPilot' not in prompt
print('PASS: Grass identity in Windows chat and both realtime protocols')

async def test(home):
    events=[]
    def out(kind,**kw):events.append((kind,kw))
    pilot=host.Pilot(home,out)
    with patch.object(host,'enable_windows_dpi_awareness'), patch.object(host,'resolve_windows_display',return_value=dict(id='2',left=-1920,top=0,width=1920,height=1080)), patch.object(host,'_get_windows_cursor_pos',return_value=(-960,540)),patch.object(win,'get_windows_virtual_bounds',return_value=(-1920,0,3840,1080)), patch.object(win,'enable_windows_dpi_awareness'), patch.object(win.WindowsExecutor,'_send_inputs') as emit:
        await pilot.handle({'type':'pointer_test'})
        emit.assert_called_once()
        actions=emit.call_args.args[0]
        assert len(actions)==1 and actions[0].u.mi.dwFlags==win.MOUSEEVENTF_MOVE|win.MOUSEEVENTF_ABSOLUTE|win.MOUSEEVENTF_VIRTUALDESK
        assert events[0]==('cursor',{'x':-960,'y':540}) and events[-1][0]=='status'
        assert pilot.session is None
        print('PASS: offline pointer diagnostic produces one intercepted MOVE, no clicks, verifies readback, no screen or model')
    with patch.object(win,'enable_windows_dpi_awareness'),patch.object(win,'get_windows_virtual_bounds',return_value=(-1920,0,3840,1080)),patch.object(win,'check_windows_uipi_target',return_value=(True,'')),patch.object(win,'_get_windows_cursor_pos',return_value=(-4,14)) as cursor,patch.object(win.WindowsExecutor,'_send_inputs') as emit:
        simulated=host.ScreenFrame(b'',1920,1080,display_bounds=(-1920,0,1920,1080))
        command=host.parse_action_line('click 960 540')
        result=await win.WindowsExecutor().execute(command,simulated)
        assert not result.ok and emit.call_count==1 and '取消点击' in host.explain(result.error),result
        cursor.return_value=(-960,540);emit.reset_mock()
        result=await win.WindowsExecutor().execute(command,simulated)
        assert result.ok and emit.call_count==2 and len(emit.call_args.args[0])==2
        print('PASS: wrong cursor blocks click; matching coordinates send one simulated click on negative-origin monitor')
    cfg=dict(type='configure' ,url='https://example.invalid/v1/chat/completions',model='mock',key='dummy-ONLY',access='ask')
    paths=[]
    def service(r):
        if r.method=='GET':return httpx.Response(404)
        assert str(r.url)==cfg['url']
        assert r.headers.get('Authorization')=='Bearer dummy-ONLY'
        body=json.loads(r.content)
        if r.url.host=='openrouter.ai':assert 'chat_template_kwargs' not in body
        assert body['model']==cfg['model'] and 'image_url' in str(body['messages'])
        assert body['messages'][0]['role']=='system' and 'You are Grass.' in str(body['messages'][0])
        paths.append(body['stream'])
        if body['stream']:
            data=json.dumps({'choices':[{'delta':{'content':'say "识别通过"\ndone "ok"\n'}}]})
            return httpx.Response(200,text='data: '+data+'\n\ndata: [DONE]\n\n',headers={'content-type':'text/event-stream'})
        decision=json.dumps(dict(task_completed=True,should_continue=False,next_action_plan=''))
        return httpx.Response(200,json={'choices':[{'message':{'content':decision}}]})
    buf=io.BytesIO();Image.new('RGB',(320,180),(0,30,50)).save(buf,format='JPEG')
    frame=host.ScreenFrame(buf.getvalue(),320,180,seq=1,display_bounds=(0,0,1920,1080))
    real=httpx.AsyncClient
    with patch.object(GlobalEscMonitor,'start',return_value=False),patch.object(host.DesktopSession,'_capture_local_target',return_value=frame) as capture,patch.object(win.WindowsExecutor,'execute',new_callable=AsyncMock) as os_action, patch.object(host.Audio,'start',new_callable=AsyncMock) as mic,patch('httpx.AsyncClient',side_effect=lambda **k:real(transport=httpx.MockTransport(service),**k)):
        await pilot.handle(cfg)
        s=await pilot.ensure_session()
        assert s.runtime.cfg.tts.enabled is False and not s.live_on and not capture.called
        assert s.runtime.vad.backend_name=='silero'
        local_asr=LocalSenseVoiceASR(s.runtime.cfg.asr,auto_download=False)
        assert (await local_asr.transcribe(bytes(32000),16000)).is_final
        assert local_asr._model_dir.resolve()==root/'models/sensevoice'
        print('PASS: no tts setting required; packaged Silero and SenseVoice on synthetic silence')
        os_action.return_value=host.ActionResult(host.parse_action_line('done "ok"'))
        await pilot.handle({'type':'text','text':'你看到什么了？'})
        await pilot.submit
        await asyncio.wait_for(s.runtime._active_task,8)
        assert ('reply',{'text':'识别通过'}) in events and paths[0],(events,paths)
        print('PASS: HTTP client and SSE with simulated image and in-memory model; no external requests')
        for model in ('google/gemma-4-31b-it:free','openrouter/free'):
            cfg.update(model=model,url='https://openrouter.ai/api/v1/chat/completions')
            await pilot.handle(cfg);events.clear();paths.clear()
            await pilot.handle({'type':'text','text':'测试视觉'})
            await pilot.submit;s=pilot.session
            await asyncio.wait_for(s.runtime._active_task,8)
            assert ('reply',{'text':'识别通过'}) in events and paths[0],(events,paths)
            print('PASS: offline transport test',model)
        capture.side_effect=RuntimeError('capture blocked')
        await pilot.handle({'type':'text','text':'下一步'})
        await pilot.submit
        await asyncio.wait_for(s.runtime._active_task,8)
        if s.cancel_task:await s.cancel_task
        assert s.runtime.is_idle and not s.gate.active and ('busy',{'on':False}) in events
        assert not mic.called
        await pilot.close_session()
        print('PASS: capture failure stops task without hanging the UI')
with tempfile.TemporaryDirectory() as d:asyncio.run(test(Path(d)))
