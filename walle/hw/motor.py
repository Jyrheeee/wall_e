"""Wheel motors (TB6612FNG). Only the motion process uses this."""

import logging

from walle import config

log = logging.getLogger(__name__)


def clamp_speed(speed):
    return max(-1.0, min(1.0, float(speed)))


class MockMotors:
    """Logs wheel speeds instead of driving motors."""

    def __init__(self):
        self._speeds = None

    def drive(self, left, right):
        """Set wheel power from -1 (full backward) to 1 (full forward)."""
        speeds = (clamp_speed(left), clamp_speed(right))
        if speeds != self._speeds:
            self._speeds = speeds
            log.info("wheels left=%+.2f right=%+.2f", *speeds)

    def stop(self):
        self.drive(0, 0)

    def close(self):
        self.stop()


def open_motors():
    if config.MOCK:
        return MockMotors()
    raise NotImplementedError("The real motor driver comes in step 9. Set WALLE_MOCK=1.")
