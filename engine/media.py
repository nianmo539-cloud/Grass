"""Windows media adapters. Call Audio from the session's asyncio loop."""
from __future__ import annotations

import asyncio
import base64
import threading
import time
from collections import deque
from contextlib import suppress

from skydive_agent.actions.windows_executor import list_windows_displays
from skydive_agent.api.skydive_session import MEDIA_HEADER, resample_pcm16
from skydive_agent.audio.tts import LocalDesktopTTSPlayer


if __package__:
    from .voice import Speaker
else:
    from voice import Speaker

RATE = 24_000
CAPTURE_BLOCKS = 32  # 1.28 s at 40 ms/block; drop oldest on sustained overload.


def devices() -> dict:
    """Enumerate only; use asyncio.to_thread(devices) from an async caller."""
    mics = [{"id": "", "name": "系统默认麦克风"}]
    displays = [{"id": "auto", "name": "自动（跟随鼠标）"}]
    # A missing audio driver must not hide the monitor list, or vice versa.
    with suppress(Exception):
        import sounddevice as sd

        for index, info in enumerate(sd.query_devices()):
            if info["max_input_channels"] > 0:
                mics.append({"id": str(info.get("index", index)), "name": str(info["name"])})
    with suppress(Exception):
        for display in list_windows_displays():
            displays.append({"id": str(display["id"]), "name": str(display["name"])})
    return {"mics": mics, "displays": displays}


class _Capture:
    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.ready = asyncio.Event()
        self.lock = threading.Lock()
        self.pending = deque(maxlen=CAPTURE_BLOCKS)
        self.closed = False
        self.origin = time.monotonic()

    def callback(self, data, frames, _time, _status):
        if not frames or len(data) != frames * 2:
            return
        # Coalesce wakeups, not audio. PortAudio reuses its input buffer.
        with self.lock:
            if self.closed:
                return
            wake = not self.pending
            self.pending.append((time.monotonic() - self.origin, bytes(data)))
        if wake:
            with suppress(RuntimeError):  # loop shutting down
                self.loop.call_soon_threadsafe(self.ready.set)

    def open(self, mic: str):
        if mic != "" and not (mic.isascii() and mic.isdecimal()):
            raise ValueError("无效的麦克风 ID")
        import sounddevice as sd

        device = int(mic) if mic else None
        info = sd.query_devices(device, kind="input")
        if info["max_input_channels"] <= 0:
            raise ValueError("所选设备不支持录音")
        if device is None:
            device = info["index"]  # pin the default for all sample-rate probes
        default_rate = round(info["default_samplerate"])
        settings = dict(device=device, channels=1, dtype="int16")
        for rate in dict.fromkeys((RATE, default_rate, 48000, 44100, 16000)):
            try:
                sd.check_input_settings(samplerate=rate, **settings)
            except sd.PortAudioError as exc:
                last_error = exc
                continue
            break
        else:
            raise last_error

        self.rate = rate
        self.stream = sd.RawInputStream(
            samplerate=rate, blocksize=round(rate * 0.04), callback=self.callback, **settings
        )
        try:
            self.stream.start()
        except Exception:
            self.stream.close()
            raise

    async def close(self):
        with self.lock:
            self.closed = True
            self.pending.clear()
        self.ready.set()
        # PortAudio close discards pending buffers on an active stream.
        await asyncio.to_thread(self.stream.close)

    async def forward(self, receive):
        seq = 0
        while not self.closed:
            await self.ready.wait()
            with self.lock:
                if self.closed:
                    return
                timestamp, pcm = self.pending.popleft()
                if not self.pending:
                    self.ready.clear()
            if self.rate != RATE:
                pcm = resample_pcm16(pcm, self.rate, RATE)
            seq += 1
            await receive(MEDIA_HEADER.pack(2, timestamp, seq) + pcm)
            if seq % 8 == 0:
                # Local VAD can complete without yielding; let stop/interrupt run.
                await asyncio.sleep(0)


class Audio:
    def __init__(self, emit):
        self.emit = emit
        self._lock = asyncio.Lock()
        self._capture = None
        self._sender = None
        self._player = LocalDesktopTTSPlayer()
        self._offline = Speaker(self._player)
        self._generation = 0
        self._speech = None
        self._playback = None

    async def start(self, mic: str, receive):
        async with self._lock:
            await self._close_mic()
            capture = _Capture()
            opening = asyncio.create_task(asyncio.to_thread(capture.open, mic))
            try:
                await asyncio.shield(opening)
            except asyncio.CancelledError:
                # Cancelling to_thread cannot cancel an OS open already in progress.
                with suppress(Exception):
                    await opening
                    await capture.close()
                raise
            self._capture = capture
            self._sender = asyncio.create_task(self._send(capture, receive))

    async def _send(self, capture, receive):
        try:
            await capture.forward(receive)
        except Exception as exc:
            async with self._lock:
                if capture is self._capture:
                    await self._close_mic()
                    self.emit("error", text=f"麦克风传输失败：{exc}")

    async def _close_mic(self):
        if self._capture is None:
            return
        capture, sender = self._capture, self._sender
        self._capture = self._sender = None
        if sender is asyncio.current_task():
            await capture.close()
            return
        sender.cancel()
        await capture.close()
        with suppress(asyncio.CancelledError):
            await sender

    async def stop(self):
        self.interrupt()
        async with self._lock:
            await self._close_mic()
        if self._playback is not None:
            await asyncio.shield(self._playback)

    def play(self, kind: str, data: dict):
        if kind == "tts.stop":
            self.interrupt()
        elif kind == "tts.speak":
            self._request(dict(data))

    def interrupt(self):
        if self._speech is not None:
            self._request(None)

    def _request(self, speech):
        self._offline.invalidate()
        self._generation += 1
        self._speech = speech
        if self._playback is None or self._playback.done():
            self._playback = asyncio.create_task(self._update_player())

    def _speak(self, speech, done):
        audio = speech.get("audio_base64")
        if speech.get("mode") == "http" and audio:
            return self._player.play_audio_bytes(
                base64.b64decode(audio, validate=True),
                mime_type=speech.get("mime_type") or "audio/wav", on_done=done,
            )
        text = str(speech.get("text") or "").strip()
        if not text:
            return False
        return self._player.speak_native(
            text, rate=float(speech.get("rate") or 1),
            voice="" if speech.get("voice")=="system" else speech.get("voice") or "", on_done=done,
        )

    def _apply(self, generation, speech, done, error):
        if generation != self._generation:
            return False
        started = False
        try:
            self._offline.cancel()
            if speech is not None:
                if str(speech.get('voice','')).startswith('kokoro:'):
                    started = self._offline.start(speech,done,error)
                elif speech.get('voice')=='system' and len(speech.get('text',''))>400:
                    started = self._offline.start_native(speech['text'],float(speech.get('rate') or 1),'',done,error)
                else:
                    started = self._speak(speech, done)
            return started
        finally:
            # A malformed replacement must not leave the previous voice playing.
            if not started:
                self._player.stop()

    def _finished(self, generation):
        if generation == self._generation and self._speech is not None:
            self._speech = None
            self.emit("tts.state", speaking=False)

    async def _update_player(self):
        # Serialize OS launches/stops, not playback duration. If interrupted
        # during launch, apply only the newest request as soon as it returns.
        loop = asyncio.get_running_loop()
        while True:
            generation, speech = self._generation, self._speech

            def done(token=generation):
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(self._finished, token)

            def error(token=generation):
                def report():
                    if token==self._generation:
                        self.emit('voice_error')
                with suppress(RuntimeError): loop.call_soon_threadsafe(report)
            try:
                started = await asyncio.to_thread(self._apply, generation, speech, done, error)
            except Exception as exc:
                started = False
                if generation == self._generation:
                    self.emit("error", text=f"语音播放失败：{exc}")
            if generation != self._generation:
                continue
            if speech is not None and self._speech is None:
                return  # on_done already fired during launch
            if not started:
                self._speech = None
            self.emit("tts.state", speaking=bool(started))
            return
