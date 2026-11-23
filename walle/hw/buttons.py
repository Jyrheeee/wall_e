"""Push-to-talk button. Only the brain process uses this."""

from walle import config


class KeyboardButton:
    """Push-to-talk from the keyboard: main toggles the event with Enter on an empty line."""

    def __init__(self, event):
        self._event = event

    def is_pressed(self):
        return self._event.is_set()

    def finish(self):
        """Called when a recording ends. If it hit the time limit, wait for the next toggle."""
        self._event.clear()


def open_push_to_talk(channels):
    if config.MOCK:
        return KeyboardButton(channels.talk)
    raise NotImplementedError(
        f"The PiTFT push-to-talk button (GPIO {config.PUSH_TO_TALK_PIN}) comes in step 9. Set WALLE_MOCK=1."
    )
