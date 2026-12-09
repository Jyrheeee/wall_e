"""Expression process: speech and the state symbol on the body PiTFT."""

import logging

from walle.animation import view
from walle.hw.audio import open_speaker
from walle.hw.display import open_display
from walle.procs.common import get_message, report_ready, setup_child

log = logging.getLogger(__name__)

STATE_SYMBOLS = {
    "listening": "sound_waves",
    "transcribing": "thinking_face",
    "thinking": "thinking_face",
}
MOOD_SYMBOLS = {
    # Only brain uses "confused" (nothing heard, or "I don't know."); the LLM's moods are the others.
    "confused": "question_mark",
    "happy": "smile",
    "excited": "stars",
    "curious": "exclamation_mark",
    "sad": "sad_face",
    "neutral": "plain_line",
}


class Face:
    """Decides the PiTFT symbol. Busy states show their symbol; otherwise the mood shows."""

    def __init__(self):
        self.state = "idle"
        self.mood = "neutral"

    def apply(self, message):
        if "mood" in message:
            self.mood = message["mood"] if message["mood"] in MOOD_SYMBOLS else "neutral"
            self.state = "idle"
        if "state" in message:
            self.state = message["state"]
        return self.symbol()

    def symbol(self):
        return STATE_SYMBOLS.get(self.state, MOOD_SYMBOLS[self.mood])


def run(channels):
    setup_child(channels)
    display = open_display()
    speaker = open_speaker()
    face = Face()
    shown = view(face.symbol(), speaking=False)
    display.show(*shown)

    report_ready(channels, "expression")
    try:
        while not channels.estop.is_set():
            display.pump()  # moves the animation along
            message = get_message(channels.expr_q)
            if message is not None:
                face.apply(message)
                if message.get("say"):
                    speaker.say(message["say"])
            # The face moves its mouth while speech plays, so check even without a message.
            current = view(face.symbol(), speaker.speaking())
            if current != shown:
                display.show(*current)
                shown = current
    finally:
        display.close()
        speaker.close()
        log.info("expression stopped")
