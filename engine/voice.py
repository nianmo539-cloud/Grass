from pathlib import Path
import atexit,time
import base64
import io
import json
import queue
import re
import subprocess
import sys
import threading
import wave
import numpy as np

ROOT=Path(__file__).resolve().parents[1]/'models'/'kokoro'
DEMO='你好，我是 Grass。今天想做点什么？你慢慢说，我在听。'
DEFAULT='kokoro:10'
VOICES={3,5,10,13,58,68}
_LOCK=threading.Lock()
_ENGINE=None

def load(root):
    import sherpa_onnx as so
    def path(name):
        p=root/name
        if not p.exists(): raise FileNotFoundError(name)
        return str(p)
    for n,size in [('model.int8.onnx',114261456),('voices.bin',53790720)]:
        if (root/n).stat().st_size!=size:raise ValueError('Incomplete offline voice data')
    kokoro=so.OfflineTtsKokoroModelConfig(model=path('model.int8.onnx'),voices=path('voices.bin'),tokens=path('tokens.txt'),lexicon=path('lexicon-us-en.txt')+','+path('lexicon-zh.txt'))
    model=so.OfflineTtsModelConfig(kokoro=kokoro,num_threads=3,provider='cpu',debug=False)
    config=so.OfflineTtsConfig(model=model,rule_fsts=','.join(path(n+'-zh.fst') for n in ['date','phone','number']),max_num_sentences=1,silence_scale=0.65)
    if not config.validate():raise ValueError('Offline speech configuration')
    return so.OfflineTts(config)

def settings(p):
    v=p.get('voice') or DEFAULT
    if v!='system' and v not in {'kokoro:'+str(i) for i in VOICES}: v=DEFAULT
    return v, (p.get('rate') if p.get('rate') in (0.85,0.95,1.0,1.1,1.2) else 1.0)

def pcm(samples):
    x=np.asarray(samples,dtype=np.float32)
    if not len(x) or not np.isfinite(x).all(): raise ValueError('No voice samples')
    x=x*min(2.0,.93/max(.001,np.max(np.abs(x))))
    return np.rint(x*32767).astype('<i2')

def clean_reply(text):
    """Use the upstream Markdown/tag rules, without its short-utterance limit."""
    from skydive_agent.audio.tts import clean_tts_text
    return clean_tts_text(text, max_chars=len(text or ''))


# Keep closing quotes with the pause. A dot/comma between digits is not a pause.
_PAUSE = re.compile(
    r'''(?P<end>[。！？!?；;…\n]+|\.+(?![\w.]))['"”’」』）)】]*'''
    r'''|(?P<clause>[，、：]+|[,：:](?!\d)|—+)['"”’」』）)】]*|\s+'''
)


def _parts(text, *, native=False):
    """Yield slices, never discard a suffix. Only scan one window ahead."""
    start = 0
    while start < len(text):
        first = start == 0 and not native
        limit = 400 if native else (18 if first else 42)
        end = min(start + limit, len(text))
        if not (native and end == len(text)):
            sentence = clause = space = 0
            # Look one character beyond the window for decimal points.
            for match in _PAUSE.finditer(text, start, min(end + 1, len(text))):
                if match.end() > end:
                    break
                if match['end']:
                    sentence = match.end()
                    if not native:
                        break
                elif match['clause']:
                    clause = match.end()
                    if first and clause - start >= 4:
                        break
                else:
                    space = match.end()
            if sentence or (first and clause) or end < len(text):
                end = sentence or clause or space or end
        yield text[start:end]
        start = end


def wav(data):
    x,hz=data
    f=io.BytesIO()
    with wave.open(f,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(hz);w.writeframes(x.tobytes())
    return f.getvalue()


def _serve(root):
    # This process imports neither host nor the desktop player. One short
    # request per line; reply text never goes on the command line or to disk.
    engine = load(root)
    for line in sys.stdin.buffer:
        text, sid, speed = json.loads(line)
        result = engine.generate(text, sid=sid, speed=speed)
        audio = wav((pcm(result.samples), engine.sample_rate))
        sys.stdout.buffer.write(base64.b64encode(audio) + b'\n')
        sys.stdout.buffer.flush()


class _Synth:
    """Keep the model warm, but isolate native inference from playback and asyncio."""
    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, '-I', '-B', str(Path(__file__).resolve()), '--synth', str(ROOT)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        self.replies = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        # A pipe read itself isn't cancellable on Windows. Only this thread
        # waits on it, and killing the child releases the read even on a hang.
        try:
            with self.proc.stdout as pipe:
                for line in pipe:
                    self.replies.put(line)
        finally:
            self.replies.put(None)

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.stdin.close()
        self.proc.wait()

    def generate(self, text, sid, speed, cancelled):
        self.proc.stdin.write(json.dumps([text, sid, speed]).encode('ascii') + b'\n')
        self.proc.stdin.flush()
        deadline=time.monotonic()+35
        while not cancelled():
            if time.monotonic()>deadline:raise TimeoutError('Speech model timeout')
            try:
                line = self.replies.get(timeout=.04)
            except queue.Empty:
                continue
            if not line:
                raise RuntimeError('Offline synthesis worker exited')
            return base64.b64decode(line.rstrip(), validate=True)
        return None


@atexit.register
def _shutdown():
    global _ENGINE
    engine, _ENGINE = _ENGINE, None
    if engine is not None:
        engine.close()


def prewarm() -> bool:
    """Synchronously prime Kokoro without playback. Call off the session loop.

    Success includes a complete inference round trip, not just Popen. Failure
    is non-fatal: the next real utterance can start a fresh worker.
    """
    global _ENGINE
    with _LOCK:
        if _ENGINE is not None:
            return True  # stream() also holds this lock until its first reply.
        try:
            _ENGINE = _Synth()
            if _ENGINE.generate('你好。', int(DEFAULT.split(':')[1]), 1.0, lambda: False):
                return True
        except Exception:
            pass
        _shutdown()
        return False


def stream(text, sid, speed, emit, cancelled):
    global _ENGINE
    emitted = False
    for part in _parts(text.strip()):
        if cancelled():
            return
        if not any(c.isalnum() for c in part):
            continue
        part = re.sub(r'(?i)\bgrass\b', 'Grass', part.strip())
        with _LOCK:
            if cancelled():
                return
            if _ENGINE is None:
                _ENGINE = _Synth()
            try:
                audio = _ENGINE.generate(part, int(sid), float(speed), cancelled)
            except Exception:
                _shutdown()
                raise
            if audio is None:  # Interrupted in flight: don't reuse a dirty pipe.
                _shutdown()
                return
        # Never hold the model lock while waiting for the player to catch up.
        if cancelled():
            return
        emit(audio)
        emitted = True
    if not emitted and not cancelled():
        raise ValueError('No voice samples')


class Speaker:
    """One active utterance. Player operations run off the session loop."""
    def __init__(self, player):
        self.player = player
        self.lock = threading.Lock()
        self.stop_event = None

    def invalidate(self):
        # Safe on the event loop, including during a slow OS player launch.
        stop = self.stop_event
        if stop is not None:
            stop.set()

    def cancel(self):
        self.invalidate()
        with self.lock:
            if self.stop_event is not None:
                self.stop_event.set()
                self.stop_event = None
                self.player.stop()
                return True
            return False

    def start(self, speech, done, error):
        voice, speed = settings(speech)
        sid = int(voice.split(':')[1])

        def produce(emit, cancelled):
            preview = ROOT / f'{sid}.wav'
            if speech.get('preview') and speed == 1 and preview.exists():
                emit(preview.read_bytes())
            else:
                stream(speech['text'], sid, speed, emit, cancelled)

        def play(item, finished):
            return self.player.play_audio_bytes(item, mime_type='audio/wav', on_done=finished)

        return self._start(produce, play, done, error)

    def start_native(self, text, rate, voice, done, error):
        # speak_native cleans each call again with a 420-character cap.
        def produce(emit, cancelled):
            for part in _parts(text, native=True):
                if cancelled():
                    return
                if part.strip():
                    emit(part.strip())

        def play(item, finished):
            return self.player.speak_native(item, rate=rate, voice=voice, on_done=finished)

        return self._start(produce, play, done, error)

    def _start(self, produce, play, done, error):
        stop = threading.Event()
        self.invalidate()
        with self.lock:
            self.invalidate()
            self.player.stop()
            self.stop_event = stop

        # Limit lookahead, and let both sides leave even if the other is stuck
        # in inference, waiting on a full queue, or missing an on_done callback.
        pending = queue.Queue(maxsize=2)
        failed = object()

        def put(item):
            while not stop.is_set():
                try:
                    pending.put(item, timeout=.04)
                    return
                except queue.Full:
                    pass

        def producer():
            try:
                produce(put, stop.is_set)
            except Exception:
                put(failed)
            else:
                put(None)

        def consumer():
            try:
                while not stop.is_set():
                    try:
                        item = pending.get(timeout=.04)
                    except queue.Empty:
                        continue
                    if item is None:
                        return
                    if item is failed:
                        raise ValueError('Synthesis failed')
                    played = threading.Event()
                    with self.lock:
                        if stop.is_set():
                            return
                        if not play(item, played.set):
                            raise OSError('Playback failed')
                    while not played.wait(.04):
                        if stop.is_set():
                            return
            except Exception:
                if not stop.is_set():
                    error()
            finally:
                with self.lock:
                    current = self.stop_event is stop and not stop.is_set()
                    if current:
                        self.stop_event = None
                    stop.set()
                if current:
                    done()

        threading.Thread(target=consumer, daemon=True).start()
        threading.Thread(target=producer, daemon=True).start()
        return True


if __name__ == '__main__' and sys.argv[1:2] == ['--synth']:
    _serve(Path(sys.argv[2]))
