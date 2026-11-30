"""Servos, driven by pigpio on GPIO pins (the robot) or by a PCA9685 board (config.SERVO_DRIVER).

main.py calls init_board once before the processes start. Each process then controls only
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
    """Convert a logical angle into the angle sent to the servo, kept inside SERVO_SAFE_RANGE."""
    points = config.SERVOS[name].get("map")
    if points:
        (logical_a, servo_a), (logical_b, servo_b) = sorted(points.items())
        angle = servo_a + (angle - logical_a) * (servo_b - servo_a) / (logical_b - logical_a)
    low, high = config.SERVO_SAFE_RANGE.get(name, (0, 180))
    return max(low, min(high, angle))


def pulse_us(angle):
    """Pulse width in microseconds for a channel angle (0 to 180, or a little beyond)."""
    low, high = config.SERVO_PULSE_US
    return low + (high - low) * angle / 180


def pulse_ticks(angle):
    """PCA9685 counter value (out of 4096 per period) for a channel angle from 0 to 180."""
    return round(pulse_us(angle) * 4096 * config.SERVO_HZ / 1_000_000)


def prescale_value():
    return round(OSCILLATOR_HZ / (4096 * config.SERVO_HZ)) - 1


def smoothstep(share):
    """S-curve from 0 to 1: slow at both ends, with zero speed at the start and the end."""
    return share * share * (3 - 2 * share)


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


def _connect_pigpio():
    import pigpio

    pi = pigpio.pi()
    if not pi.connected:
        raise OSError("can't reach the pigpio daemon. Start it with: sudo pigpiod")
    return pi


class PigpioBoard:
    """Servos wired straight to GPIO pins. The pigpio daemon times the pulses with DMA, so they stay
    steady while the CPU is busy. Each process opens its own connection; "channel" is the GPIO pin."""

    def __init__(self, pi=None, sleep=time.sleep):
        self._pi = pi if pi is not None else _connect_pigpio()
        self._sleep = sleep
        self._pins = set()

    def set_angle(self, channel, angle):
        self._pi.set_servo_pulsewidth(channel, round(pulse_us(angle)))
        self._pins.add(channel)

    def close(self):
        """Let the servos reach their last angle, then stop the pulses so they go limp.

        pigpiod keeps sending pulses after a program exits, which would hold the servos (and buzz) forever.
        """
        if self._pins:
            self._sleep(config.SERVO_OFF_DELAY)
            for pin in sorted(self._pins):
                self._pi.set_servo_pulsewidth(pin, 0)
        self._pi.stop()


def _check_driver():
    if config.SERVO_DRIVER not in ("pigpio", "pca9685"):
        raise ValueError(f'SERVO_DRIVER must be "pigpio" or "pca9685", not {config.SERVO_DRIVER!r}')


def init_board():
    """Prepare the servos once, before any process starts.

    pigpio: check that the daemon is running, so a missing daemon stops main before the processes start.
    PCA9685: set the frequency. Re-initializing it resets every channel, so only main does it.
    """
    if config.is_mock("servos"):
        log.info("servo board ready (mock)")
        return
    _check_driver()
    if config.SERVO_DRIVER == "pigpio":
        PigpioBoard().close()
        log.info("servo pins ready (pigpio)")
        return
    board = Pca9685Board()
    try:
        board.initialize()
    finally:
        board.close()
    log.info("servo board ready (PCA9685 at 0x%02x)", config.PCA9685_ADDRESS)


def open_board():
    """Open the already-initialized board without resetting it."""
    if config.is_mock("servos"):
        return MockBoard()
    _check_driver()
    return PigpioBoard() if config.SERVO_DRIVER == "pigpio" else Pca9685Board()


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

    def glide(self, angles, speed, should_stop, sleep=time.sleep, clock=time.monotonic):
        """Move to angles at an average of `speed` degrees per second, in small steps.

        Servos otherwise turn at full speed, and the arms wobble when they stop. The move follows an
        S-curve (smoothstep): it starts and ends slowly and peaks at 1.5x `speed` halfway, so the
        arm doesn't jolt at either end. Returns False as soon as should_stop() is true, leaving the
        servos where they got to.
        """
        for name in angles:
            if name not in self._names:
                raise ValueError(f"{name} belongs to another process")
        start = {name: self.angles[name] for name in angles}
        target = {name: clamp_angle(name, angle) for name, angle in angles.items()}
        distance = max((abs(target[name] - start[name]) for name in target), default=0)
        if speed and distance:
            began = clock()
            duration = distance / speed
            while (share := (clock() - began) / duration) < 1:
                eased = smoothstep(share)
                self.move({name: start[name] + (target[name] - start[name]) * eased for name in target}, quiet=True)
                if should_stop():
                    return False
                sleep(config.SERVO_STEP_SECONDS)
        self.move(target)
        return True

    def rest(self):
        self.move({name: config.SERVOS[name]["rest"] for name in self._names})

    def close(self):
        self.rest()
        self._board.close()
