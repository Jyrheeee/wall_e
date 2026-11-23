"""Servos on the PCA9685 board.

The board is initialized once by main.py (init_board). Each process then controls only
its own servos through a ServoGroup, so vision and motion never touch each other's channels.
"""

import logging

from walle import config

log = logging.getLogger(__name__)


def clamp_angle(name, angle):
    spec = config.SERVOS[name]
    return max(spec["min"], min(spec["max"], round(angle)))


def channel_angle(name, angle):
    """Convert a logical angle into the angle sent to the servo channel."""
    return 180 - angle if config.SERVOS[name]["inverted"] else angle


class MockBoard:
    def set_angle(self, channel, angle):
        pass


def init_board():
    """Set up the board once, before any process starts. Re-initializing resets every channel."""
    if config.MOCK:
        log.info("servo board ready (mock)")
        return
    raise NotImplementedError("The real PCA9685 driver comes in step 9. Set WALLE_MOCK=1.")


def open_board():
    """Open the already-initialized board without resetting it."""
    if config.MOCK:
        return MockBoard()
    raise NotImplementedError("The real PCA9685 driver comes in step 9. Set WALLE_MOCK=1.")


class ServoGroup:
    """The servos owned by one process."""

    def __init__(self, names, board=None):
        unknown = set(names) - set(config.SERVOS)
        if unknown:
            raise ValueError(f"unknown servos: {sorted(unknown)}")
        self._names = tuple(names)
        self._board = board if board is not None else open_board()
        self._angles = {}

    @property
    def angles(self):
        """The last angle sent to each servo, or its rest angle if it hasn't moved yet."""
        return {name: self._angles.get(name, config.SERVOS[name]["rest"]) for name in self._names}

    def move(self, angles, quiet=False):
        """Move servos to logical angles, clamped to each servo's limits.

        quiet logs at debug level, for face tracking, which moves the head on every frame.
        """
        for name, angle in angles.items():
            if name not in self._names:
                raise ValueError(f"{name} belongs to another process")
            angle = clamp_angle(name, angle)
            if self._angles.get(name) == angle:
                continue
            self._angles[name] = angle
            self._board.set_angle(config.SERVOS[name]["channel"], channel_angle(name, angle))
            log.log(logging.DEBUG if quiet else logging.INFO, "servo %s=%d", name, angle)

    def rest(self):
        self.move({name: config.SERVOS[name]["rest"] for name in self._names})

    def close(self):
        self.rest()
