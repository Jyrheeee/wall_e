"""Brain process: turns typed or spoken text into speech, mood, and actions.

Voice: IDLE → LISTENING (button held, recording) → TRANSCRIBING (whisper) →
THINKING (only when the LLM is needed) → ACTING (speech to expression, actions to motion) → IDLE.
"""

import json
import logging
import threading
import time

from walle import config
from walle.hw.audio import open_microphone
from walle.hw.buttons import open_push_to_talk
from walle.llm.rules import quick_reply
from walle.llm.walle_brain import WalleBrain
from walle.procs.common import get_message, report_ready, setup_child
from walle.stt import WhisperTranscriber, audio_seconds, is_speech

log = logging.getLogger(__name__)

NOT_HEARD_SAY = "Sorry, I didn't hear you."


def handle_text(text, brain, send_expression, send_actions, thinking):
    """Answer one text and send the results to the other processes."""
    needs_llm = quick_reply(text) is None
    if needs_llm:
        send_expression({"state": "thinking"})
        thinking.set()
    try:
        reply = brain.ask(text)
    finally:
        thinking.clear()
    send_expression({"say": reply["say"], "mood": reply["mood"]})
    # Chat with no actions doesn't interrupt what the robot is already doing.
    if reply["actions"]:
        send_actions(reply["actions"])
    send_expression({"state": "idle"})
    return reply


def record_while_pressed(button, microphone, should_stop, max_seconds=config.MAX_RECORD_SECONDS,
                         sleep=time.sleep, clock=time.monotonic):
    """Record while the button is held, up to max_seconds. Returns 16 kHz mono audio."""
    microphone.start()
    started = clock()
    try:
        while button.is_pressed() and not should_stop() and clock() - started < max_seconds:
            sleep(config.TICK_SECONDS)
    finally:
        audio = microphone.stop()
        button.finish()
    return audio


def transcribe_speech(audio, transcriber, send_expression, thinking):
    """Return the words in the audio, or None for silence or nothing understood."""
    send_expression({"state": "transcribing"})
    if not is_speech(audio):
        return None
    # Whisper uses every core, so vision pauses tracking just like during the LLM.
    thinking.set()
    try:
        return transcriber.transcribe(audio)
    finally:
        thinking.clear()


def handle_voice(voice, brain, send_expression, send_actions, thinking, should_stop):
    """Run one push-to-talk turn. Returns the reply, or None if nothing was heard."""
    button, microphone, transcriber = voice
    send_expression({"state": "listening"})
    audio = record_while_pressed(button, microphone, should_stop)
    started = time.perf_counter()
    text = transcribe_speech(audio, transcriber, send_expression, thinking)
    log.info("voice: recorded %.1fs, transcribed in %.2fs: %r", audio_seconds(audio), time.perf_counter() - started, text)
    if text is None:
        send_expression({"say": NOT_HEARD_SAY, "mood": "neutral"})
        send_expression({"state": "idle"})
        return None
    return handle_text(text, brain, send_expression, send_actions, thinking)


def _open_voice(channels):
    """Return (button, microphone, transcriber), or None when voice input is off or unavailable."""
    try:
        microphone = open_microphone()
        if microphone is None:
            log.info("voice input off (WALLE_MIC_BACKEND=none)")
            return None
        return open_push_to_talk(channels), microphone, WhisperTranscriber()
    except (FileNotFoundError, ImportError, OSError, RuntimeError, ValueError) as error:
        log.warning("voice input off: %s", error)
        return None


def _warm_up(brain):
    started = time.monotonic()
    if brain.warm_up():
        log.info("LLM ready, chat prompt cached in %.1fs", time.monotonic() - started)
    else:
        log.warning("LLM server not reachable at %s; chat and word problems will answer \"I don't know.\"",
                    config.LLM_URL)


def run(channels):
    setup_child(channels)
    brain = WalleBrain()
    voice = _open_voice(channels)
    threading.Thread(target=_warm_up, args=(brain,), daemon=True).start()

    def send_actions(actions):
        # The newest command replaces whatever motion is doing.
        channels.interrupt.set()
        channels.action_q.put(actions)

    report_ready(channels, "brain")
    try:
        while not channels.estop.is_set():
            if voice is not None and voice[0].is_pressed():
                reply = handle_voice(voice, brain, channels.expr_q.put, send_actions, channels.thinking,
                                     channels.estop.is_set)
                if reply is not None:
                    log.info("reply %s", json.dumps(reply))
                continue
            text = get_message(channels.text_q)
            if text is None:
                continue
            reply = handle_text(text, brain, channels.expr_q.put, send_actions, channels.thinking)
            log.info("heard %r -> %s", text, json.dumps(reply))
    finally:
        channels.thinking.clear()
        if voice is not None and hasattr(voice[0], "close"):
            voice[0].close()
        channels.action_q.cancel_join_thread()
        channels.expr_q.cancel_join_thread()
        log.info("brain stopped")
