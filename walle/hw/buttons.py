"""Buttons: push-to-talk (brain process), and the mode and emergency stop buttons (main process).

Push-to-talk is a shared event, set by Enter on an empty line (main) or by the controller's A
button (controller process). The PiTFT buttons use the Pi's pull-ups, so pressed reads LOW.
"""

from walle import config
from walle.hw.gpio import load_gpio


class TalkButton:
    """Push-to-talk held while the shared talk event is set (keyboard Enter or the controller's A)."""

    def __init__(self, event):
        self._event = event

    def is_pressed(self):
        return self._event.is_set()

    def finish(self):
        """Called when a recording ends. If it hit the time limit, wait for the next toggle."""
        self._event.clear()


class GpioButton:
    def __init__(self, pin, gpio=None):
        self._pin = pin
        self._gpio = load_gpio(gpio)
        self._gpio.setup(pin, self._gpio.IN, pull_up_down=self._gpio.PUD_UP)

    def is_pressed(self):
        return self._gpio.input(self._pin) == self._gpio.LOW

    def finish(self):
        pass

    def on_press(self, callback):
        """Call callback() on each press, from a GPIO thread."""
        self._gpio.add_event_detect(
            self._pin, self._gpio.FALLING, callback=lambda _channel: callback(), bouncetime=config.BUTTON_BOUNCE_MS
        )

    def close(self):
        self._gpio.cleanup(self._pin)


def open_push_to_talk(channels):
    return TalkButton(channels.talk)


def open_mode_button(on_press):
    """Call on_press() when the mode button is pressed. Returns the button, or None when mocked."""
    if config.is_mock("buttons"):
        return None
    button = GpioButton(config.MODE_BUTTON_PIN)
    button.on_press(on_press)
    return button


def open_estop_button(estop):
    """Set estop when the e-stop button is pressed. Returns the button, or None when mocked."""
    if config.is_mock("buttons"):
        return None
    button = GpioButton(config.ESTOP_PIN)
    button.on_press(estop.set)
    return button
