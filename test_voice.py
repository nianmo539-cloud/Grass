"""Exercise the real offline model and intercept only playback. No key, external endpoint or device."""
import asyncio,io,os,sys,tempfile,wave,threading,time
from pathlib import Path
import numpy as np
from unittest.mock import patch,Mock
here = Path(__file__).resolve().parent


async def check_prewarm(voice):
    broken = Mock()
    broken.generate.side_effect = TimeoutError('offline')
    ready = Mock()
    ready.generate.side_effect = [b'warmup', b'actual reply']
    with patch.object(voice, '_ENGINE', None), patch.object(voice, '_Synth', side_effect=[broken, ready]) as factory:
        assert not await asyncio.to_thread(voice.prewarm)
        broken.close.assert_called_once()
        assert voice._ENGINE is None
        assert all(await asyncio.gather(*(asyncio.to_thread(voice.prewarm) for _ in range(4))))
        assert factory.call_count == 2 and ready.generate.call_count == 1
        samples = []
        await asyncio.to_thread(voice.stream, '你好。', 10, 1, samples.append, lambda: False)
        assert samples == [b'actual reply'] and ready.generate.call_count == 2
        voice._shutdown()
    print('PASS: prewarm recovers from failure, concurrent calls reuse one worker, no stale reply')


def verify(b):
    with wave.open(io.BytesIO(b),'rb') as w:
        assert (w.getframerate(),w.getsampwidth(),w.getnchannels())==(24000,2,1)
        samples=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2')
        assert len(samples)>500 and samples.std()>50 and abs(samples.astype('i4')).max()<32767
        return len(samples)/24000

async def wait(fn):
    async with asyncio.timeout(35):
        while not fn():await asyncio.sleep(.02)

async def run_checks(home, root, engine):
    sys.path[:0] = [str(engine), str(root/'engine/upstream/src')]
    import host, media, voice
    from skydive_agent.api.skydive_session import GlobalEscMonitor
    await check_prewarm(voice)
    played=[]; events=[]; sink=Mock()
    def play(b,*,mime_type,on_done):
        played.append(b); on_done();return True
    sink.play_audio_bytes.side_effect=play
    with (
        patch.object(host, 'ROOT', root),
        patch.object(voice, 'ROOT', root/'models/kokoro'),
        patch.object(host, 'devices', side_effect=AssertionError('device access')),
        patch.object(media.Audio, 'start', side_effect=AssertionError('mic access')),
        patch.object(media, 'LocalDesktopTTSPlayer', return_value=sink),
        patch.object(host.DesktopSession, '_capture_local_target', side_effect=AssertionError('screen access')),
        patch.object(GlobalEscMonitor, 'start', return_value=False),
        patch('socket.socket.connect', side_effect=AssertionError('network access')),
    ):
        p=host.Pilot(home,lambda k,**kw: events.append((k,kw)))
        assert voice.settings({})==('kokoro:10',1.)
        for i,sid in enumerate(sorted(voice.VOICES)):
            await p.handle(dict(type='preview_voice',voice=f'kokoro:{sid}',rate=1.0))
            await wait(lambda:len(played)>i and p.audio._speech is None)
            assert verify(played[-1])>3 and played[-1]==(voice.ROOT/f'{sid}.wav').read_bytes()
        assert len(set(played))==6 and voice._ENGINE is None and p.session is None and not sink.speak_native.called
        print('PASS: 6 distinct cached samples, 24 kHz PCM, no network, devices, model credentials or speech synthesis needed',flush=True)
        assert await asyncio.to_thread(voice.prewarm)
        worker = voice._ENGINE
        assert worker is not None and len(played) == 6
        assert await asyncio.to_thread(voice.prewarm) and voice._ENGINE is worker
        print('PASS: real Kokoro warmed without playback', flush=True)
        cfg=dict(type='configure',tts=True,model='test',url='http://127.0.0.1:11434/v1',rate=1.1,voice='kokoro:10')
        await p.handle(cfg); s=await p.ensure_session();start=time.monotonic()
        await s.maybe_speak_reply('你好，我是你的桌面助手。文档已经保存好了。还需要我做点什么呢？')
        await wait(lambda:len(played)>6)
        print('First chunk after',round(time.monotonic()-start,2),'s',flush=True)
        await wait(lambda:p.audio._speech is None)
        assert voice._ENGINE is worker
        assert len(played)>=8 and all(verify(x)>0 for x in played[6:]) and not s._is_tts_speaking(),events
        print('PASS: dynamic offline reply -> real Kokoro CPU model -> multiple WAV segments -> fake speaker',flush=True)
        s.runtime.cfg.tts.voice='system';parts=[]
        def native(part,*,rate,voice,on_done):parts.append(part);on_done();return True
        sink.speak_native.side_effect=native
        text='这是一段朗读测试。'*100+'最后一句。';await s.maybe_speak_reply(text);await wait(lambda:p.audio._speech is None)
        assert ''.join(parts)==text and len(parts)>=3 and not s._is_tts_speaking(),parts
        print('PASS: system speech preserves the end of a long reply across multiple calls')
        s.runtime.cfg.tts.voice='kokoro:10'
        count=len(played);entered=threading.Event();release=threading.Event();returned=threading.Event()
        def slow(text,sid,speed,emit,cancelled):
            entered.set();release.wait(4);emit(played[0]);returned.set()
        with patch.object(voice,'stream',slow):
            await s.maybe_speak_reply('测试中断');await wait(entered.is_set)
            await p.handle(dict(type='stop'));release.set();await wait(returned.is_set);await asyncio.sleep(.12)
        assert len(played)==count and p.audio._speech is None and not any(k=='error' for k,d in events)
        print('PASS: stop suppresses late audio even during inference')


if __name__ == '__main__':
    # Default: exercise source edits without restaging. An explicit bundle
    # still tests exactly its shipped engine, as in the release smoke test.
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else here/'dist/Grass'
    engine = root/'engine' if len(sys.argv) > 1 else here/'engine'
    with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {
        'USERPROFILE': d, 'HOME': d, 'LOCALAPPDATA': d, 'APPDATA': d,
    }):
        asyncio.run(run_checks(Path(d), root, engine))
