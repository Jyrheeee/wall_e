"""Real hardware drivers, tested against fake GPIO and I2C modules."""

import importlib

import pytest

from walle import config
from walle.hw import servos
from walle.hw.buttons import GpioButton
from walle.hw.motor import GpioMotors
from walle.hw.servos import Pca9685Board, PigpioBoard, pulse_ticks, pulse_us, prescale_value
from walle.hw.ultrasonic import Hcsr04, MockUltrasonic, echo_to_cm, open_ultrasonic


class FakePwm:
    def __init__(self, pin, frequency):
        self.pin = pin
        self.frequency = frequency
        self.duty = None
        self.stopped = False

    def start(self, duty):
        self.duty = duty

    def ChangeDutyCycle(self, duty):
        self.duty = duty

    def stop(self):
        self.stopped = True


class FakeGpio:
    BCM, OUT, IN, HIGH, LOW, PUD_UP, FALLING = "BCM", "OUT", "IN", 1, 0, "PUD_UP", "FALLING"

    def __init__(self, inputs=None):
        self.mode = None
        self.setups = {}
        self.levels = {}
        self.pwms = {}
        self.cleaned = []
        self.events = {}
        self.inputs = inputs or {}

    def setwarnings(self, value):
        pass

    def setmode(self, mode):
        self.mode = mode

    def setup(self, pin, direction, initial=None, pull_up_down=None):
        self.setups[pin] = (direction, pull_up_down)
        if initial is not None:
            self.levels[pin] = initial

    def output(self, pin, level):
        self.levels[pin] = level

    def input(self, pin):
        value = self.inputs.get(pin, self.HIGH)
        return value() if callable(value) else value

    def PWM(self, pin, frequency):
        self.pwms[pin] = FakePwm(pin, frequency)
        return self.pwms[pin]

    def add_event_detect(self, pin, edge, callback, bouncetime):
        self.events[pin] = (edge, callback, bouncetime)

    def cleanup(self, pins):
        self.cleaned.append(pins)


LEFT = config.MOTOR_PINS["left"]
RIGHT = config.MOTOR_PINS["right"]


def test_motors_use_bcm_pins_and_start_stopped():
    gpio = FakeGpio()
    GpioMotors(gpio)
    assert gpio.mode == "BCM"
    for pins in (LEFT, RIGHT):
        assert all(gpio.setups[pin][0] == "OUT" for pin in pins.values())
        assert gpio.pwms[pins["pwm"]].duty == 0
        assert gpio.pwms[pins["pwm"]].frequency == config.MOTOR_PWM_HZ


def test_motors_set_direction_and_power(monkeypatch):
    monkeypatch.setattr(config, "MOTOR_INVERT", {"left": False, "right": False})
    gpio = FakeGpio()
    motors = GpioMotors(gpio)
    motors.drive(0.6, -0.3)
    assert (gpio.levels[LEFT["in1"]], gpio.levels[LEFT["in2"]]) == (1, 0)
    assert (gpio.levels[RIGHT["in1"]], gpio.levels[RIGHT["in2"]]) == (0, 1)
    assert gpio.pwms[LEFT["pwm"]].duty == pytest.approx(60)
    assert gpio.pwms[RIGHT["pwm"]].duty == pytest.approx(30)


def test_mirrored_right_motor_drives_forward_with_in2_high():
    # The teammate's testing/motor.py drives forward with motor_a(1), motor_b(-1).
    assert config.MOTOR_INVERT == {"left": False, "right": True}
    gpio = FakeGpio()
    GpioMotors(gpio).drive(1, 1)
    assert (gpio.levels[LEFT["in1"]], gpio.levels[LEFT["in2"]]) == (1, 0)
    assert (gpio.levels[RIGHT["in1"]], gpio.levels[RIGHT["in2"]]) == (0, 1)


# The teammate's controller code, checked on the robot: stick up drives forward, right turns right.
# motor_a/motor_b(d) set IN1 = (d == 1) and IN2 = (d == -1); A is the left wheel, B the right.
TEAMMATE_DRIVES = {"forward": (1, -1), "backward": (-1, 1), "turn_left": (-1, -1), "turn_right": (1, 1)}


@pytest.mark.parametrize("name, speeds", [
    ("forward", (1, 1)), ("backward", (-1, -1)), ("turn_left", (-1, 1)), ("turn_right", (1, -1)),
])
def test_wheel_pins_match_the_teammates_tested_controller(name, speeds):
    gpio = FakeGpio()
    GpioMotors(gpio).drive(*speeds)
    for pins, direction in zip((LEFT, RIGHT), TEAMMATE_DRIVES[name]):
        assert (gpio.levels[pins["in1"]], gpio.levels[pins["in2"]]) == (int(direction == 1), int(direction == -1))


def test_motors_brake_on_stop():
    gpio = FakeGpio()
    motors = GpioMotors(gpio)
    motors.drive(1, 1)
    motors.stop()
    assert (gpio.levels[LEFT["in1"]], gpio.levels[LEFT["in2"]]) == (1, 1)
    assert gpio.pwms[LEFT["pwm"]].duty == 0


def test_motor_invert_flips_one_wheel(monkeypatch):
    monkeypatch.setattr(config, "MOTOR_INVERT", {"left": True, "right": False})
    gpio = FakeGpio()
    GpioMotors(gpio).drive(0.5, 0.5)
    assert (gpio.levels[LEFT["in1"]], gpio.levels[LEFT["in2"]]) == (0, 1)
    assert (gpio.levels[RIGHT["in1"]], gpio.levels[RIGHT["in2"]]) == (1, 0)


def test_motors_close_releases_pins():
    gpio = FakeGpio()
    motors = GpioMotors(gpio)
    motors.close()
    assert all(pwm.stopped for pwm in gpio.pwms.values())
    assert set(gpio.cleaned[0]) == {pin for pins in config.MOTOR_PINS.values() for pin in pins.values()}


class FakeBus:
    def __init__(self):
        self.writes = []
        self.closed = False

    def write_byte_data(self, address, register, value):
        self.writes.append(("byte", address, register, value))

    def write_i2c_block_data(self, address, register, data):
        self.writes.append(("block", address, register, list(data)))

    def close(self):
        self.closed = True


def test_prescale_for_50_hz():
    assert prescale_value() == 121


@pytest.mark.parametrize("angle, expected_us", [(0, 500), (90, 1450), (180, 2400)])
def test_pulse_ticks(monkeypatch, angle, expected_us):
    monkeypatch.setattr(config, "SERVO_PULSE_US", (500, 2400))
    assert pulse_ticks(angle) == round(expected_us * 4096 / 20000)


def test_pulse_us_uses_the_teammates_range():
    # The teammate's code sends 1000 us at 0 and 2000 us at 180, and allows angles a little below 0.
    assert config.SERVO_PULSE_US == (1000, 2000)
    assert (pulse_us(0), pulse_us(90), pulse_us(180)) == (1000, 1500, 2000)
    assert pulse_us(-18) == 900


class FakePigpio:
    def __init__(self):
        self.pulses = []
        self.stopped = False

    def set_servo_pulsewidth(self, pin, width):
        self.pulses.append((pin, width))

    def stop(self):
        self.stopped = True


def test_pigpio_board_sends_pulse_widths_to_pins():
    pi = FakePigpio()
    PigpioBoard(pi).set_angle(19, 45)
    assert pi.pulses == [(19, 1250)]


def test_pigpio_board_turns_pulses_off_after_the_last_move():
    pi = FakePigpio()
    sleeps = []
    board = PigpioBoard(pi, sleep=sleeps.append)
    group = servos.ServoGroup(config.ARM_SERVOS, board=board)
    group.move({"left_shoulder": 90, "right_shoulder": 90})
    group.close()
    pins = sorted(config.SERVOS[name]["channel"] for name in config.ARM_SERVOS)
    assert sleeps == [config.SERVO_OFF_DELAY]
    assert pi.pulses[-2:] == [(pin, 0) for pin in pins]
    assert pi.stopped


def test_pigpio_board_without_moves_closes_at_once():
    pi = FakePigpio()
    PigpioBoard(pi, sleep=lambda s: pytest.fail("slept")).close()
    assert pi.pulses == [] and pi.stopped


def test_servo_pins_match_the_teammates_wiring():
    pins = {name: spec["channel"] for name, spec in config.SERVOS.items()}
    assert pins == {"head_pan": 4, "head_tilt": 26, "left_shoulder": 12, "right_shoulder": 19}
    used = {pin for pins in config.MOTOR_PINS.values() for pin in pins.values()} | set(config.PITFT_BUTTON_PINS)
    assert not used & set(pins.values())


def test_unknown_servo_driver_is_refused(monkeypatch):
    monkeypatch.setattr(config, "MOCK_DEVICES", frozenset())
    monkeypatch.setattr(config, "SERVO_DRIVER", "smbus")
    with pytest.raises(ValueError):
        servos.open_board()


def test_board_initialize_sets_frequency_and_turns_outputs_off():
    bus = FakeBus()
    Pca9685Board(bus).initialize()
    registers = [(register, value) for _, address, register, value in bus.writes if address == 0x40]
    assert (servos.PRESCALE, 121) in registers
    assert registers.index((servos.MODE1, 0x10)) < registers.index((servos.PRESCALE, 121))
    assert registers[-1] == (servos.ALL_LED_OFF_H, 0x10)


def test_board_set_angle_writes_one_block_per_channel():
    bus = FakeBus()
    Pca9685Board(bus).set_angle(3, 90)
    ticks = pulse_ticks(90)
    assert bus.writes == [("block", 0x40, servos.LED0_ON_L + 12, [0, 0, ticks & 0xFF, ticks >> 8])]


def test_servo_group_closes_its_board():
    bus = FakeBus()
    group = servos.ServoGroup(config.ARM_SERVOS, board=Pca9685Board(bus))
    group.close()
    assert bus.closed


def test_button_reads_low_as_pressed():
    level = {"value": 1}
    gpio = FakeGpio(inputs={17: lambda: level["value"]})
    button = GpioButton(17, gpio)
    assert gpio.setups[17] == ("IN", "PUD_UP")
    assert not button.is_pressed()
    level["value"] = 0
    assert button.is_pressed()


def test_button_calls_back_on_press():
    gpio = FakeGpio()
    presses = []
    GpioButton(26, gpio).on_press(lambda: presses.append(1))
    edge, callback, bounce = gpio.events[26]
    assert edge == "FALLING" and bounce == config.BUTTON_BOUNCE_MS
    callback(26)
    assert presses == [1]


def test_echo_to_cm():
    assert echo_to_cm(0.001) == pytest.approx(17.15)


class EchoGpio(FakeGpio):
    """Echo goes high a little after the trigger, and stays high for `high_seconds`."""

    def __init__(self, clock, high_seconds):
        super().__init__()
        self.clock = clock
        self.high_seconds = high_seconds
        self.rise_at = None

    def output(self, pin, level):
        super().output(pin, level)
        if pin == config.ULTRASONIC_PINS["trigger"] and level == self.LOW:
            self.rise_at = self.clock.now + 0.0002

    def input(self, pin):
        self.clock.now += 0.00001
        if self.high_seconds is None or self.rise_at is None or self.clock.now < self.rise_at:
            return self.LOW
        return self.HIGH if self.clock.now < self.rise_at + self.high_seconds else self.LOW


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def ultrasonic_pins(monkeypatch):
    monkeypatch.setattr(config, "ULTRASONIC_PINS", {"trigger": 14, "echo": 15})


def test_ultrasonic_without_pins_uses_the_mock(monkeypatch):
    monkeypatch.setattr(config, "MOCK_DEVICES", frozenset())
    monkeypatch.setattr(config, "ULTRASONIC_PINS", None)

    class Channels:
        fake_distance = type("Value", (), {"value": -1})()

    sensor = open_ultrasonic(Channels())
    assert isinstance(sensor, MockUltrasonic) and sensor.distance_cm() is None


@pytest.mark.usefixtures("ultrasonic_pins")
def test_hcsr04_measures_the_echo_length():
    clock = Clock()
    sensor = Hcsr04(EchoGpio(clock, high_seconds=20 * 2 / 34300), clock=clock, sleep=clock.sleep)
    assert sensor.distance_cm() == pytest.approx(20, abs=0.5)


@pytest.mark.usefixtures("ultrasonic_pins")
def test_hcsr04_returns_none_without_an_echo():
    clock = Clock()
    sensor = Hcsr04(EchoGpio(clock, high_seconds=None), clock=clock, sleep=clock.sleep)
    assert sensor.distance_cm() is None


def test_hcsr04_needs_pins(monkeypatch):
    monkeypatch.setattr(config, "ULTRASONIC_PINS", {"trigger": None, "echo": None})
    with pytest.raises(ValueError):
        Hcsr04(FakeGpio())


@pytest.mark.parametrize(
    "setting, expected",
    [
        ("1", config.MOCKABLE_DEVICES),
        ("all", config.MOCKABLE_DEVICES),
        ("0", frozenset()),
        ("none", frozenset()),
        ("motors, servos", frozenset({"motors", "servos"})),
    ],
)
def test_mock_setting_picks_devices(monkeypatch, setting, expected):
    monkeypatch.setenv("WALLE_MOCK", setting)
    try:
        assert importlib.reload(config).MOCK_DEVICES == expected
    finally:
        monkeypatch.delenv("WALLE_MOCK")
        importlib.reload(config)


def test_mock_setting_rejects_unknown_devices(monkeypatch):
    monkeypatch.setenv("WALLE_MOCK", "motors,lasers")
    try:
        with pytest.raises(ValueError, match="lasers"):
            importlib.reload(config)
    finally:
        monkeypatch.delenv("WALLE_MOCK")
        importlib.reload(config)
