"""Hardware-free tests: PYTHONPATH=work/mini-src/src python -B work/grass/test_media.py."""
import asyncio
import base64
import struct
import sys
import threading
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

from engine import media
from engine.speech_upgrade import gate_pcm
from skydive_agent.audio.vad import EnergyVAD, SileroVAD, rms_dbfs
from skydive_agent.config import VADConfig
from skydive_agent.api.skydive_session import SkydiveAppSession


class MediaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sd = Mock(PortAudioError=OSError)
        self.enterContext(patch.dict(sys.modules, sounddevice=self.sd))
        self.monitors = self.enterContext(patch.object(media, "list_windows_displays"))
        player = self.enterContext(patch.object(media, "LocalDesktopTTSPlayer"))
        self.player = player.return_value
        self.player.speak_native.return_value = True
        self.player.play_audio_bytes.return_value = True
        self.info = dict(index=7, name="USB", max_input_channels=2, default_samplerate=44100.0)
        self.sd.query_devices.return_value = self.info
        self.stream = self.sd.RawInputStream.return_value
        self.events = asyncio.Queue()
        self.audio = media.Audio(lambda kind, **kw: self.events.put_nowait((kind, kw)))
        self.addAsyncCleanup(self.audio.stop)

    async def event(self):
        return await asyncio.wait_for(self.events.get(), 2)

    def test_enumeration_is_passive_and_keeps_device_ids(self):
        self.sd.query_devices.return_value = [dict(max_input_channels=0), self.info]
        self.monitors.return_value = [dict(id=2, name="副屏", width=1234)]
        result = media.devices()
        self.assertEqual(result["mics"][0]["id"], "")
        self.assertEqual(result["mics"][1:], [{"id": "7", "name": "USB"}])
        self.assertEqual(result["displays"][0]["id"], "auto")
        self.assertEqual(result["displays"][1:], [{"id": "2", "name": "副屏"}])
        self.sd.query_devices.side_effect = OSError()
        self.assertEqual(media.devices()["displays"], result["displays"])
        self.monitors.side_effect = OSError()
        self.assertEqual(media.devices(), {k: v[:1] for k, v in result.items()})
        self.sd.RawInputStream.assert_not_called()
        self.assertFalse(self.player.mock_calls)

    async def test_resampled_packet_accepted_by_original_session(self):
        self.sd.check_input_settings.side_effect = [OSError("rate"), None]
        bridge = Mock(push_audio_24k=AsyncMock())
        session = Mock(live_on=True)
        session._realtime_active.return_value = True
        session._ensure_realtime_bridge.return_value = bridge
        packets = asyncio.Queue()

        async def receive(raw):
            await SkydiveAppSession.handle_binary(session, raw)
            packets.put_nowait(raw)

        self.sd.RawInputStream.assert_not_called()
        await self.audio.start("7", receive)
        options = self.sd.RawInputStream.call_args.kwargs
        self.assertEqual([c.kwargs["device"] for c in self.sd.check_input_settings.call_args_list], [7, 7])
        self.assertEqual(options["device"], 7)
        self.assertEqual((options["channels"], options["dtype"]), (1, "int16"))
        self.assertEqual((options["samplerate"], options["blocksize"]), (44100, 1764))
        for seq in (1, 2):
            await asyncio.to_thread(options["callback"], b"\x23\x01" * 1764, 1764, None, None)
            raw = await asyncio.wait_for(packets.get(), 2)
            kind, timestamp, number = struct.unpack_from(">BdI", raw)
            self.assertEqual((kind, number), (2, seq))
            self.assertGreaterEqual(timestamp, 0)
            self.assertEqual(raw[13:], b"\x23\x01" * 960)
            bridge.push_audio_24k.assert_awaited_with(raw[13:])

    async def test_short_stall_preserves_order_timestamps_and_buffer_copies(self):
        packets = asyncio.Queue()

        async def receive(packet):
            packets.put_nowait(packet)

        await self.audio.start("", receive)
        cb = self.sd.RawInputStream.call_args.kwargs["callback"]
        buffer = bytearray(1920)
        for i in range(12):
            buffer[:] = struct.pack("<h", i) * 960
            cb(buffer, 960, None, None)
        last = 0
        for i in range(12):
            packet = await asyncio.wait_for(packets.get(), 2)
            kind, timestamp, seq = media.MEDIA_HEADER.unpack_from(packet)
            self.assertEqual((kind, seq), (2, i + 1))
            self.assertGreaterEqual(timestamp, last)
            last = timestamp
            self.assertEqual(packet[13:], struct.pack("<h", i) * 960)

    async def test_stall_keeps_bounded_fifo_and_stop_discards_callbacks(self):
        received = asyncio.Queue()
        resume = asyncio.Event()

        async def receive(raw):
            received.put_nowait(raw[13:])
            await resume.wait()

        await self.audio.start("", receive)
        self.sd.query_devices.assert_called_once_with(None, kind="input")
        cb = self.sd.RawInputStream.call_args.kwargs["callback"]
        cb(b"12", 1, None, None)
        self.assertEqual(await asyncio.wait_for(received.get(), 2), b"12")
        loop = asyncio.get_running_loop()
        with patch.object(loop, "call_soon_threadsafe", wraps=loop.call_soon_threadsafe) as wake:
            for i in range(1000):
                cb(struct.pack("<h", i), 1, None, None)
            self.assertEqual(wake.call_count, 1)
        await asyncio.sleep(0)
        self.assertTrue(received.empty())
        resume.set()
        for i in range(1000 - media.CAPTURE_BLOCKS, 1000):
            self.assertEqual(await asyncio.wait_for(received.get(), 2), struct.pack("<h", i))
        cb(b"56", 1, None, None)  # pending at stop
        await self.audio.stop()
        await self.audio.stop()
        cb(b"34", 1, None, None)
        await asyncio.sleep(0)
        self.assertTrue(received.empty())
        self.stream.close.assert_called_once()

    async def test_bad_device_and_start_failure_do_not_fall_back(self):
        for bad in ("-1", "USB", " "):
            with self.assertRaises(ValueError):
                await self.audio.start(bad, AsyncMock())
        self.sd.query_devices.assert_not_called()
        self.stream.start.side_effect = PermissionError("denied")
        with self.assertRaisesRegex(PermissionError, "denied"):
            await self.audio.start("7", AsyncMock())
        self.sd.RawInputStream.assert_called_once()
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs["device"], 7)
        self.stream.close.assert_called_once()

    async def test_cancel_during_open_closes_late_stream_off_loop(self):
        entered = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()
        main = threading.get_ident()
        threads = []

        def start():
            threads.append(threading.get_ident())
            loop.call_soon_threadsafe(entered.set)
            release.wait(2)

        self.stream.start.side_effect = start
        self.stream.close.side_effect = lambda: threads.append(threading.get_ident())
        task = asyncio.create_task(self.audio.start("7", AsyncMock()))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.stream.close.assert_called_once()
        self.assertNotIn(main, threads)

    async def test_receiver_failure_releases_mic(self):
        await self.audio.start("7", AsyncMock(side_effect=RuntimeError("offline")))
        self.sd.RawInputStream.call_args.kwargs["callback"](b"12", 1, None, None)
        kind, data = await self.event()
        self.assertEqual(kind, "error")
        self.assertIn("offline", data["text"])
        self.stream.close.assert_called_once()

    def test_tts_gate_keeps_silence_between_spikes_and_respects_aec(self):
        cfg = VADConfig()
        session = Mock(client_capabilities={"tts"})
        session._is_tts_speaking.return_value = True
        session.runtime.cfg.vad = cfg
        loud, bleed, soft = (struct.pack("<h", x) * 640 for x in (4000, 500, 1100))
        for vad in (EnergyVAD(cfg), SileroVAD(cfg, prob_fn=lambda win: float(rms_dbfs(win) > -38))):
            session.runtime.vad = vad
            for pcm in [loud, bleed, bleed] * 6:
                gated = gate_pcm(session, pcm, rms_dbfs(pcm))
                self.assertEqual(gated, pcm if pcm == loud else bytes(len(pcm)))
                self.assertFalse(vad.feed(gated))
            self.assertEqual(gate_pcm(session, soft, rms_dbfs(soft)), bytes(len(soft)))
            isolated = gate_pcm(session, soft, rms_dbfs(soft), headphones=True)
            self.assertEqual(isolated, soft if vad.backend_name == 'silero' else bytes(len(soft)))
            for _ in range(4):
                vad.feed(gate_pcm(session, loud, rms_dbfs(loud)))
            self.assertTrue(vad.in_speech)
            self.assertIs(gate_pcm(session, bleed, -36), bleed)
            vad.reset()
        session.client_capabilities.add("hardware_aec")
        self.assertIs(gate_pcm(session, bleed, -36), bleed)
        session.client_capabilities.clear()
        session._is_tts_speaking.return_value = False
        self.assertIs(gate_pcm(session, bleed, -36), bleed)

    async def test_http_session_vad_barge_in_stops_player_and_keeps_asr(self):
        # Use the upstream non-realtime path without constructing a desktop runtime.
        s = object.__new__(SkydiveAppSession)
        s.live_on = s._tts_client_speaking = s._audio_logged_nonzero = True
        s._realtime_active = lambda: False
        s._tts_speaking_until = 0
        s._tts_synth_task = None
        s._tts_utterance_id = s._utterance_gen = 0
        s.client_capabilities = {"tts"}
        s.runtime = Mock(_state="idle")
        cfg = VADConfig()
        s.runtime.cfg.vad = cfg
        s.runtime.vad = SileroVAD(cfg, prob_fn=lambda win: float(rms_dbfs(win) > -38))
        s._cancel_partial_asr = Mock()
        s._spawn_asr_job = Mock()
        s.set_label = AsyncMock()
        s.emit = AsyncMock(side_effect=lambda kind, **data: self.audio.play(kind, data))
        self.audio.play("tts.speak", {"text": "reading"})
        await self.event()
        for seq, level in enumerate([4000] * 4 + [0] * 14, 1):
            raw = media.MEDIA_HEADER.pack(2, seq * .04, seq) + struct.pack("<h", level) * 960
            await s.handle_binary(raw)
            if seq == 1:
                self.assertTrue(s._is_tts_speaking())
        s.emit.assert_any_await("tts.stop", reason="voice_barge_in")
        self.assertEqual(await self.event(), ("tts.state", {"speaking": False}))
        self.player.stop.assert_called_once()
        s._spawn_asr_job.assert_called_once()
        self.assertTrue(s._spawn_asr_job.call_args.args[0].startswith(struct.pack("<h", 4000) * 512))

    async def test_local_speech_http_and_stale_completion(self):
        self.audio.play("say", {"text": "ignore"})
        self.audio.play("tts.speak", {"text": " 你好 ", "rate": 1.2, "voice": "V"})
        self.assertEqual(await self.event(), ("tts.state", {"speaking": True}))
        old = self.player.speak_native.call_args.kwargs["on_done"]
        self.player.speak_native.assert_called_once_with("你好", rate=1.2, voice="V", on_done=old)
        self.audio.play("tts.speak", dict(mode="http", audio_base64=base64.b64encode(b"mock").decode(),
                                            mime_type="audio/mpeg"))
        self.assertEqual(await self.event(), ("tts.state", {"speaking": True}))
        done = self.player.play_audio_bytes.call_args.kwargs["on_done"]
        self.player.play_audio_bytes.assert_called_once_with(b"mock", mime_type="audio/mpeg", on_done=done)
        await asyncio.to_thread(old)
        self.assertTrue(self.events.empty())
        await asyncio.to_thread(done)
        self.assertEqual(await self.event(), ("tts.state", {"speaking": False}))

    async def test_interrupt_during_launch_does_not_restart_speech(self):
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        release = threading.Event()

        def launch(*args, **kwargs):
            loop.call_soon_threadsafe(entered.set)
            release.wait(2)
            return True

        self.player.speak_native.side_effect = launch
        self.audio.play("tts.speak", {"text": "first"})
        await asyncio.wait_for(entered.wait(), 2)
        self.audio.play("tts.speak", {"text": "pending"})
        self.audio.interrupt()
        release.set()
        await self.audio.stop()
        self.player.speak_native.assert_called_once()
        self.player.stop.assert_called_once()
        self.assertEqual(await self.event(), ("tts.state", {"speaking": False}))
        self.assertTrue(self.events.empty())

    async def test_invalid_http_payload_stops_previous_voice(self):
        self.audio.play("tts.speak", {"text": "first"})
        await self.event()
        self.audio.play("tts.speak", {"mode": "http", "audio_base64": "!"})
        self.assertEqual((await self.event())[0], "error")
        self.assertEqual(await self.event(), ("tts.state", {"speaking": False}))
        self.player.play_audio_bytes.assert_not_called()
        self.player.stop.assert_called_once()

    async def test_interrupt_and_stop(self):
        for stop in (self.audio.interrupt, lambda: self.audio.play("tts.stop", {}), None):
            self.audio.play("tts.speak", {"text": "hello"})
            self.assertEqual(await self.event(), ("tts.state", {"speaking": True}))
            if stop:
                stop()
            else:
                await self.audio.stop()
            self.assertEqual(await self.event(), ("tts.state", {"speaking": False}))
        self.assertEqual(self.player.stop.call_args_list, [call()] * 3)
        self.sd.RawInputStream.assert_not_called()


if __name__ == "__main__":
    unittest.main()
