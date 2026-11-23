"""Servos on the PCA9685 board.

The board is initialized once by main.py (init_board). Each process then controls only
its own servos through a ServoGroup, so vision and motion never touch each other's channels.
"""

import logging
import time

from walle import config

log = logging.getLogger(__name__)

# PCA9685 registers
MODE1 = 0x00
MODE2 = 0x01
LED0_ON_L = 0x06
ALL_LED_OFF_H = 0xFD
PRESCALE = 0xFE
OSCILLATOR_HZ = 25_000_000


def clamp_angle(name, angle):
    spec = config.SERVOS[name]
    return max(spec["min"], min(spec["max"], round(angle)))


def channel_angle(name, angle):
    """Convert a logical angle into the angle sent to the servo channel."""
    return 180 - angle if config.SERVOS[name]["inverted"] else angle


def pulse_ticks(angle):
    """PCA9685 counter value (out of 4096 per period) for a channel angle from 0 to 180."""
    low, high = config.SERVO_PULSE_US
    pulse_us = low + (high - low) * angle / 180
    return round(pulse_us * 4096 * config.SERVO_HZ / 1_000_000)


def prescale_value():
    return round(OSCILLATOR_HZ / (4096 * config.SERVO_HZ)) - 1


class MockBoard:
    def set_angle(self, channel, angle):
        pass

    def close(self):
        pass


def _open_bus():
    try:
        from smbus2 import SMBus
    except ImportError:
        from smbus import SMBus
    return SMBus(config.I2C_BUS)


class Pca9685Board:
    """PCA9685 over I2C. Each channel write is one I2C transaction, so processes can share the bus."""

    def __init__(self, bus=None):
        self._bus = bus if bus is not None else _open_bus()

    def initialize(self):
        """Set 50 Hz and turn every output off. Only main.py calls this, once."""
        write = self._bus.write_byte_data
        address = config.PCA9685_ADDRESS
        write(address, MODE2, 0x04)  # totem-pole outputs, which servo inputs expect
        write(address, MODE1, 0x10)  # sleep, which is required to change the prescaler
        write(address, PRESCALE, prescale_value())
        write(address, MODE1, 0x20)  # wake with register auto-increment
        time.sleep(0.005)  # the oscillator needs 500 us to start
        write(address, MODE1, 0xA0)  # restart PWM, keep auto-increment
        write(address, ALL_LED_OFF_H, 0x10)  # all outputs off until a process moves its servos

    def set_angle(self, channel, angle):
        ticks = pulse_ticks(angle)
        register = LED0_ON_L + 4 * channel
        self._bus.write_i2c_block_data(config.PCA9685_ADDRESS, register, [0, 0, ticks & 0xFF, ticks >> 8])

    def close(self):
        self._bus.close()


def init_board():
    """Set up the board once, before any process starts. Re-initializing resets every channel."""
    if config.is_mock("servos"):
        log.info("servo board ready (mock)")
        return
    board = Pca9685Board()
    try:
        board.initialize()
    finally:
        board.close()
    log.info("servo board ready (PCA9685 at 0x%02x)", config.PCA9685_ADDRESS)


def open_board():
    """Open the already-initialized board without resetting it."""
    return MockBoard() if config.is_mock("servos") else Pca9685Board()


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
        self._board.close()
