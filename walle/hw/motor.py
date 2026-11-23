"""Wheel motors (TB6612FNG). Only the motion process uses this."""

import logging

from walle import config
from walle.hw.gpio import load_gpio

log = logging.getLogger(__name__)


def clamp_speed(speed):
    return max(-1.0, min(1.0, float(speed)))


class _Motors:
    def __init__(self):
        self._speeds = None

    def drive(self, left, right):
        """Set wheel power from -1 (full backward) to 1 (full forward)."""
        speeds = (clamp_speed(left), clamp_speed(right))
        if speeds != self._speeds:
            self._speeds = speeds
            log.info("wheels left=%+.2f right=%+.2f", *speeds)
            self._apply(*speeds)

    def _apply(self, left, right):
        pass

    def stop(self):
        self.drive(0, 0)

    def close(self):
        self.stop()


class MockMotors(_Motors):
    """Logs wheel speeds instead of driving motors."""


class GpioMotors(_Motors):
    """TB6612FNG with the Lab 3 wiring: IN1/IN2 set direction, PWM sets power."""

    def __init__(self, gpio=None):
        super().__init__()
        self._gpio = load_gpio(gpio)
        self._pins = [pin for pins in config.MOTOR_PINS.values() for pin in pins.values()]
        self._pwms = {}
        for side, pins in config.MOTOR_PINS.items():
            for pin in pins.values():
                self._gpio.setup(pin, self._gpio.OUT, initial=self._gpio.LOW)
            self._pwms[side] = self._gpio.PWM(pins["pwm"], config.MOTOR_PWM_HZ)
            self._pwms[side].start(0)
        if config.MOTOR_STANDBY_PIN is not None:
            self._gpio.setup(config.MOTOR_STANDBY_PIN, self._gpio.OUT, initial=self._gpio.HIGH)
            self._pins.append(config.MOTOR_STANDBY_PIN)

    def _apply(self, left, right):
        for side, speed in (("left", left), ("right", right)):
            pins = config.MOTOR_PINS[side]
            if config.MOTOR_INVERT[side]:
                speed = -speed
            high, low = self._gpio.HIGH, self._gpio.LOW
            if speed == 0:
                # IN1 and IN2 both high is the TB6612's short brake, which stops faster than coasting.
                in1, in2 = high, high
            else:
                in1, in2 = (high, low) if speed > 0 else (low, high)
            self._gpio.output(pins["in1"], in1)
            self._gpio.output(pins["in2"], in2)
            self._pwms[side].ChangeDutyCycle(abs(speed) * 100)

    def close(self):
        self.stop()
        for pwm in self._pwms.values():
            pwm.stop()
        self._gpio.cleanup(self._pins)


def open_motors():
    return MockMotors() if config.is_mock("motors") else GpioMotors()
