"""The Switch Pro Controller over Bluetooth, read with evdev. Only the controller process uses this.

Linux's hid-nintendo driver exposes it as an input device. The controller can switch off or
drop its Bluetooth link at any time, so reads raise OSError then and the caller reconnects.
"""

import logging
import select

from walle import config

log = logging.getLogger(__name__)


def normalize(value, minimum, maximum):
    """Map a raw axis value to -1 (minimum) .. 1 (maximum)."""
    if maximum <= minimum:
        return 0.0
    center = (minimum + maximum) / 2
    return max(-1.0, min(1.0, (value - center) / ((maximum - minimum) / 2)))


class EvdevGamepad:
    """Keeps the current state of the configured buttons and sticks."""

    def __init__(self, device=None):
        import evdev

        self._device = device if device is not None else self._find(evdev)
        codes = evdev.ecodes.ecodes
        self._buttons = {codes[code]: name for name, code in config.CONTROLLER_BUTTONS.items()}
        self._axes = {codes[code]: name for name, code in config.CONTROLLER_AXES.items()}
        # Start from where the sticks and buttons are now; events only report changes.
        self._ranges, self._axis_values = {}, {}
        for code, name in self._axes.items():
            info = self._device.absinfo(code)
            self._ranges[name] = (info.min, info.max)
            self._axis_values[name] = self._axis(name, info.value)
        self._pressed = {self._buttons[code] for code in self._device.active_keys() if code in self._buttons}
        self._key_type = evdev.ecodes.EV_KEY
        self._abs_type = evdev.ecodes.EV_ABS

    @staticmethod
    def _find(evdev):
        for path in evdev.list_devices():
            device = evdev.InputDevice(path)
            if device.name == config.CONTROLLER_NAME:
                return device
            device.close()
        raise LookupError(f'no "{config.CONTROLLER_NAME}" input device; press HOME on the controller to connect')

    @property
    def name(self):
        return self._device.name

    def poll(self, timeout):
        """Read the events waiting, or wait up to `timeout` seconds for some. Raises OSError when disconnected."""
        ready, _, _ = select.select([self._device.fd], [], [], timeout)
        if not ready:
            return
        for event in self._device.read():
            if event.type == self._key_type and event.code in self._buttons:
                name = self._buttons[event.code]
                if event.value:
                    self._pressed.add(name)
                else:
                    self._pressed.discard(name)
            elif event.type == self._abs_type and event.code in self._axes:
                name = self._axes[event.code]
                self._axis_values[name] = self._axis(name, event.value)

    def _axis(self, name, raw):
        value = normalize(raw, *self._ranges[name])
        return -value if config.CONTROLLER_INVERT_Y and name.endswith("_y") else value

    def pressed(self):
        """Names (keys of CONTROLLER_BUTTONS) of the buttons held now."""
        return frozenset(self._pressed)

    def axis(self, name):
        """A stick axis (keys of CONTROLLER_AXES) from -1 to 1. Up and left are negative."""
        return self._axis_values[name]

    def close(self):
        try:
            self._device.close()
        except OSError:
            pass


def open_gamepad():
    """Connect to the controller. Raises LookupError if it isn't connected, ImportError without evdev."""
    return EvdevGamepad()
