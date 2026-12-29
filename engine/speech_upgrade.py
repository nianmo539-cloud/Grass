"""Local (HTTP model) microphone gate. No player, hardware or global hooks.

In the staged handle_binary, replace the anti-echo early-return block just
before `for ev in self.runtime.vad.feed(pcm16k):` with:

    from speech_upgrade import gate_pcm
    pcm16k = gate_pcm(self, pcm16k, chunk_db)

Keep the realtime branch and the upstream speech_start -> interrupt_tts path.
"""


def gate_pcm(session, pcm: bytes, dbfs: float, *, headphones: bool = False) -> bytes:
    """Keep VAD time continuous without treating a volume spike as speech.

    Only opt into headphones for known isolated playback. A loud speaker can
    sound like real speech to Silero; this energy gate is not echo cancellation.
    """
    vad = session.runtime.vad
    if (not session._is_tts_speaking() or vad.in_speech
            or 'hardware_aec' in session.client_capabilities):
        return pcm

    floor = float(session.runtime.cfg.vad.speech_dbfs)
    # Stay at least as strict as upstream for speakers and energy-only VAD.
    if headphones and vad.backend_name == 'silero':
        threshold = max(floor + 6.0, -32.0)
    else:
        threshold = max(floor + 9.0, -26.0)
    # Dropping a block altogether lets non-adjacent transients accumulate
    # towards start_ms. Feed equal-duration silence so the detector resets.
    return pcm if dbfs >= threshold else bytes(len(pcm))
