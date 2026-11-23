"""Shared access to RPi.GPIO (on this Pi it's rpi-lgpio, the lgpio-based drop-in)."""


def load_gpio(gpio=None):
    """Return the GPIO module set to BCM numbering. Tests pass a fake module."""
    if gpio is None:
        import RPi.GPIO as gpio
    gpio.setwarnings(False)
    gpio.setmode(gpio.BCM)
    return gpio
