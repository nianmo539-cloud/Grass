"""Test the real Grass gate/parser/runtime with fake windows, input sink, capture and model."""
import asyncio,sys,ctypes,io,tempfile,json,time
from pathlib import Path
from unittest.mock import patch,Mock,AsyncMock
from contextlib import ExitStack
app=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent/'dist/Grass'
sys.path.insert(0,str(app/'engine'))
import host,game_input as k,local_models as local,voice
from PIL import Image
from skydive_agent.api.skydive_session import GlobalEscMonitor
from skydive_agent.llm.client import LLMCallResult
parse=host.parse_action_line
async def until(fn):
    async with asyncio.timeout(8):
        while not fn():await asyncio.sleep(.01)
class Model:
    last_usage={};last_ttft_ms=1
    async def stream_fast_action(self,messages):
        assert '归档示例' in str(messages)
        assert 'hold KEY' in str(messages) and '简洁中文' in str(messages) and 'Game keyboard mode' in str(messages)
        if '改成轻点' in str(messages):yield 'press F10 30\ndone "sent"\n'
        else:yield 'hold shift+w 3000\ndone "sent"\n'
    async def reflect_low_thinking(self,messages):
        return LLMCallResult(content=json.dumps(dict(task_completed=True,should_continue=False,next_action_plan='')))
    async def aclose(self):pass
async def test(home,m):
    pressed=[];fg=[99];state=set();err=[None];notes=[]
    def winthread(hwnd,pid):
        if pid:pid._obj.value=55
        return 1
    def sink(self,items):
        for item in items:
            key=item.u.ki
            if err[0]==key.wScan:raise RuntimeError('test failure')
            pressed.append((key.wVk,key.wScan,key.dwFlags))
    for key,func in {'_foreground':lambda:fg[0],'_window_thread':winthread,'_layout':lambda _:1,'_state':lambda key:0x8000 if key in state else 0,'_map':lambda vk,*_:{87:17,16:42,121:68,32:57,38:0xe048}.get(vk,0)}.items():m.enter_context(patch.object(k,key,func))
    m.enter_context(patch.object(k.win.WindowsExecutor,'_send_inputs',sink));uipi=m.enter_context(patch.object(k.win,'check_windows_uipi_target',return_value=(True,'')))
    async def no_gui(self,cmd,frame):
        assert cmd.verb=='done',cmd.verb
        return host.ActionResult(cmd,True)
    m.enter_context(patch.object(k.win.WindowsExecutor,'execute',no_gui))
    m.enter_context(patch.object(GlobalEscMonitor,'start',return_value=False));m.enter_context(patch.object(host.Audio,'start',new_callable=AsyncMock))
    stream=io.BytesIO();Image.new('RGB',(320,180)).save(stream,format='JPEG')
    frame=host.ScreenFrame(stream.getvalue(),320,180,seq=1,display_bounds=(-1920,0,1920,1080))
    capture=m.enter_context(patch.object(host.DesktopSession,'_capture_local_target',return_value=frame))
    m.enter_context(patch('skydive_agent.agent.runtime.UnifiedDualModeLLM',return_value=Model()))
    m.enter_context(patch('socket.socket.connect',side_effect=AssertionError('No network')))
    assert ctypes.sizeof(k.win._INPUT)==40
    assert parse('hold shift+w 1.2s').args=={'keys':['shift','w'],'ms':1200}
    assert parse('press W 100ms').args['ms']==100
    assert k.interpret(parse('press 空格').args,True)==('SPACE',[32],110)
    assert k.interpret(parse('press F10').args)==('F10',[121],45)
    for bad in ['hold w','hold w -10','press w 1','hold a 11s','press w 30 xxx','hotkey ctrl++w','press w foo']:assert not parse(bad),bad
    for args in [dict(key='w',duration=1),dict(key='w',ms=20000),dict(keys=['ctrl','unknown']),dict(key='w+w'),dict(key='w',ms=True)]:
        try:k.interpret(args);raise AssertionError(args)
        except k.InputError:pass
    print('PASS parser, scan ABI, aliases, limits, no partial chords')
    game=((99,55),True);obj=dict(hwnd=99,pid=55,scan=True)
    pilot=host.Pilot(home,lambda kind,**d:notes.append((kind,d)))
    await pilot.handle(dict(type='key_test',game=obj,key='W',ms=120));await pilot.testing
    assert pressed==[(0,17,8),(0,17,10)] and not capture.called and not pilot.session and any(t=='test_result' and d['on'] for t,d in notes)
    pressed.clear();await pilot.handle(dict(type='key_test',game=obj,key='Space',ms=3000));await until(lambda:pressed);await pilot.handle(dict(type='stop'));assert pressed==[(0,57,8),(0,57,10)]
    print('PASS offline test / stop releases Space without AI or screen')
    sess=Mock();gate=host.Gate(sess,None,'full');gate.game=game
    for cmd,expected in [('press up 20',[(0,72,9),(0,72,11)]),('press F10 20',[(0,68,8),(0,68,10)])]:
        pressed.clear();assert (await gate.execute(parse(cmd),frame)).ok and pressed==expected,pressed
    gate.game=((99,55),False);pressed.clear();assert (await gate.execute(parse('press W 20'),frame)).ok and pressed==[(87,0,0),(87,0,2)]
    for bad in ('type "W"','move 3 3'):
        assert not (await gate.execute(parse(bad),frame)).ok
    assert (await gate.run_safe_bash('echo test')).exit_code!=0
    print('PASS scan F10, extended arrow, alternate virtual W and target isolation')
    for mode in ('wrong','preheld','uipi','switch','fail','stop','escape','cancel'):
        gate=host.Gate(sess,None,'full');gate.game=game;pressed.clear()
        if mode=='wrong':fg[0]=12
        if mode=='preheld':state.add(87)
        if mode=='uipi':uipi.return_value=(False,'')
        if mode=='fail':err[0]=17
        task=asyncio.create_task(gate.execute(parse('hold shift+w 3000'),frame))
        if mode in ('switch','stop','escape','cancel'):
            await until(lambda:len(pressed)==2)
            if mode=='switch':fg[0]=12
            if mode=='stop':gate.revoke()
            if mode=='escape':state.add(27)
            if mode=='cancel':task.cancel()
        try:assert not (await asyncio.wait_for(task,1)).ok
        except asyncio.CancelledError:assert mode=='cancel'
        expected=[] if mode in ('wrong','preheld','uipi') else [(0,42,8),(0,42,10)] if mode=='fail' else [(0,42,8),(0,17,8),(0,17,10),(0,42,10)]
        assert pressed==expected,(mode,pressed);fg[0]=99;state.clear();uipi.return_value=(True,'');err[0]=None
    print('PASS wrong foreground, physical key, UIPI, switch, partial failure, stop, Esc, cancellation and reverse key-up')
    gate=host.Gate(sess,None,'ask');gate.game=game;pressed.clear();task=asyncio.create_task(gate.execute(parse('press W'),frame));await until(lambda:gate.pending);assert not pressed;gate.answer(next(iter(gate.pending)),True);fg[0]=100;assert not (await task).ok and not pressed;fg[0]=99
    print('PASS approval rechecks target before first keydown')
    cfg=dict(type='configure',url='http://127.0.0.1:11434/v1',model='test',access='full',edge=1920,preference='简洁中文',headphones=True,remember=True,watch=False,recall=['归档示例'])
    await pilot.handle(cfg);await pilot.handle(dict(type='text',text='让我往前跑三秒',game=obj));await until(lambda:len(pressed)>=2)
    assert pilot.session.runtime.cfg.agent.watch_max_edge==1920
    assert pilot.session.headphones and pilot.session.remember and not pilot.session.runtime.cfg.context.restore_recent_memory
    assert not pilot.session.runtime.cfg.agent.proactive_screen_watch
    assert pilot.session._ensure_realtime_bridge()._execute_action.__self__ is pilot.session.gate
    t=time.monotonic();await pilot.handle(dict(type='text',text='改成轻点F10',game=obj));await until(lambda:len(pressed)>=6);assert time.monotonic()-t<2
    assert pressed==[(0,42,8),(0,17,8),(0,17,10),(0,42,10),(0,68,8),(0,68,10)],pressed
    await pilot.handle(dict(type='stop'));print('PASS model loop -> real parser -> intercepted Shift+W -> user revises during hold -> release -> F10')
    gate=host.Gate(sess,None,'full');m.enter_context(patch.object(host.tools,'desktop',return_value=home))
    for kind in ('create_pptx','create_xlsx'):
        cmd=gate.parse_tool(kind+' {}');result=await gate.run_safe_bash(cmd);assert result.exit_code==0 and result==await gate.run_safe_bash(cmd);assert len(list(home.glob('*.'+kind[7:])))==1
    import adobe_tools as adobe
    for kind in ('compose_ae','compose_ps'):
        payload=dict(name='demo',width=1920,height=1080,layers=[dict(text='中文 ");alert(1);//',x=45,y=70,color='#6765FF',size=48)])
        if kind=='compose_ae':payload['layers'][0]['keys']=[[0,25,70,0],[1.25,45,70,100]]
        command=gate.parse_tool(kind+' '+json.dumps(payload))
        with patch.object(adobe,'executable',return_value=home/adobe.APPS[kind][0]),patch.object(adobe,'launch') as call:
            assert (await gate.run_safe_bash(command)).exit_code==0
            await gate.run_safe_bash(command);call.assert_called_once()
            jsx=adobe.script(kind,call.call_args.args[2]);assert 'alert(1)' not in jsx and 'saveAs' not in jsx
            if kind=='compose_ae':assert 'setValueAtTime' in jsx
            else:assert 'LayerKind.TEXT' in jsx
            payload['script']='unexpected';assert (await gate.run_safe_bash(kind+' '+json.dumps(payload))).exit_code!=0
            call.assert_called_once()
    print('PASS Adobe schema, escaping, dispatch and deduplication (no real application launch)')
    from PIL import ImageDraw,ImageFont
    image=Image.new('RGB',(640,180),'white');ImageDraw.Draw(image).text((40,36),'GRASS',font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',72),fill='black')
    buf=io.BytesIO();image.save(buf,'JPEG');sess.runtime._latest_frame=host.ScreenFrame(buf.getvalue(),640,180,display_bounds=(-1280,0,1280,360))
    with patch.object(k,'focus',side_effect=k.InputError('synthetic mode')):
        result=await gate.run_safe_bash(gate.parse_tool('locate "GRASS"'))
        assert result.exit_code==0 and 'OCR' in result.stdout and '[(' in result.stdout,result
        print('PASS Windows OCR on synthetic frame:',result.stdout)
    print('PASS gated editable Office files and replay deduplication')
    async def answer(client,url,body=None,**kw):
        if url.endswith('/api/tags'):return {'models':[{'name':'test'},{'name':'cloud:test'}]}
        if url.endswith('/api/show'):return {'capabilities':['vision']}
        if url.endswith('/api/v1/models'):return {'models':[{'key':'studio','type':'vlm'}]}
        assert url.endswith('/chat/completions') and 'data:image/png' in str(body)
        return {'choices':[{'message':{'content':'red green blue yellow purple'}}]}
    with patch.object(local,'_json',answer),patch.object(local.random,'sample',return_value=list(local._COLORS)[:5]):
        assert not (await local.check('https://example.org','abc'))[0]
        await pilot.handle(dict(type='discover'));await pilot.probe;models=notes[-1][1]['models'];assert len(models)==2,models
        await pilot.handle(dict(type='check_model',**models[0]));await pilot.probe;assert notes[-1][1]['on']
    s='你好，这是第十五段。'*90+'最后一句。';assert ''.join(voice._parts(voice.clean_reply(s)))==s and ''.join(voice._parts(s,native=True))==s
    print('PASS simulated discovery + synthetic vision challenge, no network; long speech preserves ending')
with tempfile.TemporaryDirectory() as d,ExitStack() as m:asyncio.run(test(Path(d),m))
