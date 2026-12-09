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
from walle.llm.rules import UNKNOWN_SAY, parse_command, quick_reply
from walle.llm.walle_brain import WalleBrain
from walle.procs.common import get_message, report_ready, setup_child
from walle.stt import WhisperTranscriber, audio_seconds, is_speech, speech_rms

log = logging.getLogger(__name__)

NOT_HEARD_SAY = "Sorry, I didn't hear you."
# A face-only mood: the PiTFT shows a question mark when the robot didn't understand. The reply
# keeps its own mood, so LLM scoring doesn't change.
CONFUSED_MOOD = "confused"


def face_mood(reply):
    """The mood to show for a reply: confused for "I don't know.", else the reply's mood."""
    return CONFUSED_MOOD if reply["say"] == UNKNOWN_SAY else reply["mood"]


def handle_text(text, brain, send_expression, send_actions, send_gestures, thinking):
    """Answer one text and send the results to the other processes.

    Only commands go to motion as a new command, which stops whatever the robot was doing.
    The nod or head shake that comes with a chat or math answer goes straight to the head,
    so asking a question while the robot drives doesn't stop it.
    """
    is_command = parse_command(text) is not None
    needs_llm = not is_command and quick_reply(text) is None
    if needs_llm:
        send_expression({"state": "thinking"})
        thinking.set()
    try:
        reply = brain.ask(text)
    finally:
        thinking.clear()
    send_expression({"say": reply["say"], "mood": face_mood(reply)})
    if reply["actions"]:
        (send_actions if is_command else send_gestures)(reply["actions"])
    send_expression({"state": "idle"})
    return reply


def record_while_pressed(button, microphone, should_stop, max_seconds=config.MAX_RECORD_SECONDS,
                         sleep=time.sleep, clock=time.monotonic):
    """Record while the button is held, up to max_seconds. Returns 16 kHz mono audio."""
    try:
        microphone.start()
        started = clock()
        try:
            while button.is_pressed() and not should_stop() and clock() - started < max_seconds:
                sleep(config.TICK_SECONDS)
        finally:
            audio = microphone.stop()
    finally:
        button.finish()
    return audio


def transcribe_speech(audio, transcriber, send_expression, thinking):
    """Return the words in the audio, or None for silence or nothing understood."""
    send_expression({"state": "transcribing"})
    log.info("voice level %.0f (speech from %d)", speech_rms(audio), config.SILENCE_RMS)
    if not is_speech(audio):
        return None
    # Whisper uses every core, so vision pauses tracking just like during the LLM.
    thinking.set()
    try:
        return transcriber.transcribe(audio)
    finally:
        thinking.clear()


def handle_voice(voice, brain, send_expression, send_actions, send_gestures, thinking, should_stop):
    """Run one push-to-talk turn. Returns the reply, or None if nothing was heard."""
    button, microphone, transcriber = voice
    send_expression({"state": "listening"})
    try:
        audio = record_while_pressed(button, microphone, should_stop)
    except Exception as error:  # a mic that fails mid-run must not take the whole robot down
        log.error("microphone failed: %s", error)
        audio = b""
    started = time.perf_counter()
    text = transcribe_speech(audio, transcriber, send_expression, thinking)
    log.info("voice: recorded %.1fs, transcribed in %.2fs: %r", audio_seconds(audio), time.perf_counter() - started, text)
    if text is None:
        send_expression({"say": NOT_HEARD_SAY, "mood": CONFUSED_MOOD})
        send_expression({"state": "idle"})
        return None
    return handle_text(text, brain, send_expression, send_actions, send_gestures, thinking)


class PressDetector:
    """Reports a press only when the button goes from released to pressed.

    A button still held after a recording hits its time limit doesn't start a second one.
    """

    def __init__(self):
        self._was_pressed = False

    def new_press(self, pressed):
        started = pressed and not self._was_pressed
        self._was_pressed = pressed
        return started


def _open_voice(channels):
    """Return (button, microphone, transcriber), or None when voice input is off or unavailable."""
    button = None
    try:
        microphone = open_microphone()
        if microphone is None:
            log.info("voice input off (WALLE_MIC_BACKEND=none)")
            return None
        button = open_push_to_talk(channels)
        return button, microphone, WhisperTranscriber()
    except (FileNotFoundError, ImportError, OSError, RuntimeError, ValueError) as error:
        log.warning("voice input off: %s", error)
        if button is not None and hasattr(button, "close"):
            button.close()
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
        # Numbering each command lets motion and vision drop anything older, with no race.
        with channels.command_id.get_lock():
            channels.command_id.value += 1
            command = channels.command_id.value
        channels.action_q.put((command, actions))

    def send_gestures(actions):
        for action in actions:
            channels.head_q.put((None, action["type"]))

    presses = PressDetector()
    report_ready(channels, "brain")
    try:
        while not channels.estop.is_set():
            if voice is not None and presses.new_press(voice[0].is_pressed()):
                reply = handle_voice(voice, brain, channels.expr_q.put, send_actions, send_gestures,
                                     channels.thinking, channels.estop.is_set)
                if reply is not None:
                    log.info("reply %s", json.dumps(reply))
                continue
            text = get_message(channels.text_q)
            if text is None:
                continue
            reply = handle_text(text, brain, channels.expr_q.put, send_actions, send_gestures, channels.thinking)
            log.info("heard %r -> %s", text, json.dumps(reply))
    finally:
        channels.thinking.clear()
        if voice is not None and hasattr(voice[0], "close"):
            voice[0].close()
        for message_queue in (channels.action_q, channels.expr_q, channels.head_q):
            message_queue.cancel_join_thread()
        log.info("brain stopped")
