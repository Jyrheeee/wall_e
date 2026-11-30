"""HC-SR04 ultrasonic distance sensor at the front. Only the motion process uses this."""

import time

from walle import config
from walle.hw.gpio import load_gpio

SPEED_OF_SOUND_CM_PER_S = 34300
ECHO_TIMEOUT_S = 0.03  # about 5 m there and back; no echo by then means nothing is in range


def echo_to_cm(seconds):
    """The echo travels to the object and back, so halve the distance."""
    return seconds * SPEED_OF_SOUND_CM_PER_S / 2


class MockUltrasonic:
    """Returns the distance typed with "!distance <cm>" in main. A negative value means nothing in range."""

    def __init__(self, shared_distance):
        self._distance = shared_distance

    def distance_cm(self):
        """Return the distance in cm, or None when nothing is in range."""
        distance = self._distance.value
        return None if distance < 0 else distance

    def close(self):
        pass


class Hcsr04:
    """Times the echo pulse by polling GPIO. Accurate to about a centimeter on the Pi."""

    def __init__(self, gpio=None, clock=time.perf_counter, sleep=time.sleep):
        pins = config.ULTRASONIC_PINS or {}
        self._trigger = pins.get("trigger")
        self._echo = pins.get("echo")
        if self._trigger is None or self._echo is None:
            raise ValueError("Set ULTRASONIC_PINS in config.py")
        self._gpio = load_gpio(gpio)
        self._clock = clock
        self._sleep = sleep
        self._gpio.setup(self._trigger, self._gpio.OUT, initial=self._gpio.LOW)
        self._gpio.setup(self._echo, self._gpio.IN)

    def _wait_for(self, level, deadline):
        while self._gpio.input(self._echo) != level:
            if self._clock() > deadline:
                return False
        return True

    def distance_cm(self):
        """Return the distance in cm, or None when no echo comes back in time."""
        self._gpio.output(self._trigger, self._gpio.HIGH)
        self._sleep(0.00001)  # a 10 us pulse starts a measurement
        self._gpio.output(self._trigger, self._gpio.LOW)
        if not self._wait_for(self._gpio.HIGH, self._clock() + ECHO_TIMEOUT_S):
            return None
        rise = self._clock()
        if not self._wait_for(self._gpio.LOW, rise + ECHO_TIMEOUT_S):
            return None
        return echo_to_cm(self._clock() - rise)

    def close(self):
        self._gpio.cleanup([self._trigger, self._echo])


def open_ultrasonic(channels):
    """The real sensor, or the mock one when it's mocked or not wired (ULTRASONIC_PINS is None)."""
    if config.is_mock("ultrasonic") or config.ULTRASONIC_PINS is None:
        return MockUltrasonic(channels.fake_distance)
    return Hcsr04()
