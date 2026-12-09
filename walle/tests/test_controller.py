"""Controller mode: stick and button logic, the controller process, and how motion and vision apply it."""

import multiprocessing
import os

import pytest

from walle import config
from walle.channels import create_channels
from walle.gamepad import (
    MANUAL_INDEX, DriveLock, arm_velocity, deadzone, drive_command, head_velocity, is_fresh, step_angles,
)
from walle.hw import buttons
from walle.hw.gamepad import normalize
from walle.main import toggle_mode
from walle.procs.controller import STILL, Controller, button_commands
from walle.procs.motion import ManualControl
from walle.procs.vision import manual_head_step

ZONE = config.CONTROLLER_DEADZONE


@pytest.fixture
def channels():
    return create_channels(multiprocessing.get_context("spawn"))


def drain(message_queue):
    messages = []
    while True:
        try:
            messages.append(message_queue.get(timeout=0.2))
        except Exception:
            return messages


# --- stick and button logic ---

def test_deadzone():
    assert deadzone(0.2, 0.25) == 0
    assert deadzone(-0.3, 0.25) == -0.3


@pytest.mark.parametrize(
    "x, y, wheels",
    [
        (0, -1, (1, 1)),  # stick up: forward
        (0, 1, (-1, -1)),  # down: backward
        (-1, 0, (-1, 1)),  # left: turn left in place
        (1, 0, (1, -1)),  # right: turn right in place
        (0.1, -0.1, (0, 0)),  # inside the dead zone
        (0.5, -0.8, (1, 1)),  # the axis pushed further wins
        (-0.9, 0.4, (-1, 1)),
    ],
)
def test_drive_command_uses_the_teammates_four_directions(x, y, wheels):
    assert drive_command(x, y, ZONE) == wheels


def test_drive_lock_waits_for_a_centered_stick():
    lock = DriveLock()
    assert lock.update(0, -1, False, ZONE) == (0, 0)  # pushed at the start: ignored
    assert lock.update(0, 0, False, ZONE) == (0, 0)  # centered: now armed
    assert lock.update(0, -1, False, ZONE) == (1, 1)
    assert lock.update(0, -1, True, ZONE) == (0, 0)  # minus stops and locks again
    assert lock.update(0, -1, False, ZONE) == (0, 0)
    lock.update(0, 0, False, ZONE)
    assert lock.update(1, 0, False, ZONE) == (1, -1)


def test_head_velocity_follows_the_stick_through_the_mounting_signs():
    speed = config.CONTROLLER_HEAD_SPEED
    assert head_velocity(1, 0, ZONE, speed, 1, 1) == (speed, 0)
    # This robot: a larger pan angle looks left (PAN_SIGN -1), so stick right lowers the angle.
    assert head_velocity(1, 0, ZONE, speed, -1, 1) == (-speed, 0)
    assert head_velocity(0, 1, ZONE, speed, -1, 1) == (0, speed)  # pulled down: look down
    assert head_velocity(0.1, 0.1, ZONE, speed, 1, 1) == (0, 0)


def test_arm_velocity_and_steps():
    assert arm_velocity(True, False, 60) == 60
    assert arm_velocity(False, True, 60) == -60
    assert arm_velocity(True, True, 60) == 0
    assert step_angles({"a": 90, "b": 90}, {"a": 60, "b": 0}, 0.5) == {"a": 120}


def test_is_fresh():
    assert is_fresh(10.0, 10.2, 0.3)
    assert not is_fresh(10.0, 10.5, 0.3)
    assert not is_fresh(10.0, 9.0, 0.3)  # a time from the future is suspicious, so not fresh


def test_normalize_axis():
    assert normalize(0, -32767, 32767) == 0
    assert normalize(32767, -32767, 32767) == 1
    assert normalize(-40000, -32767, 32767) == -1
    assert normalize(128, 0, 255) == pytest.approx(0.0039, abs=0.001)


def test_button_commands():
    assert button_commands({"nod", "rest"}) == [[{"type": "nod"}]]
    assert button_commands({"wave", "dance", "stop"}) == [[{"type": "dance"}], [{"type": "wave"}], [{"type": "stop"}]]
    assert button_commands({"talk"}) == []


# --- the controller process ---

class FakePad:
    def __init__(self):
        self.held = set()
        self.axes = {"drive_x": 0.0, "drive_y": 0.0, "head_x": 0.0, "head_y": 0.0}

    def pressed(self):
        return frozenset(self.held)

    def axis(self, name):
        return self.axes[name]


def test_a_button_is_push_to_talk_in_both_modes(channels):
    controller, pad = Controller(channels, clock=lambda: 5.0), FakePad()
    pad.held = {"talk"}
    controller.update(pad)
    assert channels.talk.is_set()
    pad.held = set()
    controller.update(pad)
    assert not channels.talk.is_set()
    channels.controller_mode.set()
    pad.held = {"talk"}
    controller.update(pad)
    assert channels.talk.is_set()


def test_releasing_a_does_not_clear_a_keyboard_toggle(channels):
    controller, pad = Controller(channels), FakePad()
    channels.talk.set()  # the keyboard's Enter started talking
    controller.update(pad)
    assert channels.talk.is_set()


def test_voice_mode_ignores_sticks_and_gesture_buttons(channels):
    controller, pad = Controller(channels, clock=lambda: 7.0), FakePad()
    pad.axes["drive_y"] = -1.0
    pad.held = {"wave", "left_arm_up"}
    controller.update(pad)
    assert list(channels.manual[:]) == STILL
    assert channels.manual_at.value == 7.0  # still checks in, so motion knows it's alive
    assert drain(channels.action_q) == []


def test_controller_mode_drives_moves_the_head_and_arms(channels):
    channels.controller_mode.set()
    controller, pad = Controller(channels), FakePad()
    controller.update(pad)  # centered sticks arm the wheels
    pad.axes.update(drive_y=-1.0, head_x=1.0)
    pad.held = {"right_arm_up"}
    controller.update(pad)
    values = channels.manual[:]
    assert values[MANUAL_INDEX["left"]] == values[MANUAL_INDEX["right"]] == config.DRIVE_SPEED
    assert values[MANUAL_INDEX["head_pan"]] == config.CONTROLLER_HEAD_SPEED * config.PAN_SIGN
    assert values[MANUAL_INDEX["right_shoulder"]] == config.CONTROLLER_ARM_SPEED
    assert values[MANUAL_INDEX["left_shoulder"]] == 0


def test_gesture_stop_and_rest_buttons(channels):
    channels.controller_mode.set()
    controller, pad = Controller(channels), FakePad()
    pad.held = {"nod"}
    controller.update(pad)
    controller.update(pad)  # held, not pressed again: no second command
    pad.held = {"stop", "rest"}
    controller.update(pad)
    sent = [actions for _, actions in drain(channels.action_q)]
    assert sent == [[{"type": "nod"}], [{"type": "stop"}]]
    assert channels.command_id.value == 2
    assert channels.rest_requests.value == 1


def test_disconnect_stops_everything_and_lets_go_of_talk(channels):
    channels.controller_mode.set()
    controller, pad = Controller(channels), FakePad()
    controller.update(pad)
    pad.axes["drive_y"] = -1.0
    pad.held = {"talk"}
    controller.update(pad)
    controller.release()
    assert not channels.talk.is_set()
    assert list(channels.manual[:]) == STILL
    controller.update(None)  # still disconnected
    assert list(channels.manual[:]) == STILL


# --- motion and vision apply it ---

class FakeMotors:
    def __init__(self):
        self.calls = []

    def drive(self, left, right):
        self.calls.append((left, right))


class FakeArms:
    def __init__(self):
        self.angles = {name: config.SERVOS[name]["rest"] for name in config.ARM_SERVOS}
        self.rests = 0

    def move(self, angles, quiet=False):
        self.angles.update({name: round(angle) for name, angle in angles.items()})

    def rest(self):
        self.rests += 1
        self.angles = {name: config.SERVOS[name]["rest"] for name in config.ARM_SERVOS}


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def values(left=0.0, right=0.0, left_arm=0.0, right_arm=0.0):
    result = [0.0] * 6
    result[MANUAL_INDEX["left"]], result[MANUAL_INDEX["right"]] = left, right
    result[MANUAL_INDEX["left_shoulder"]], result[MANUAL_INDEX["right_shoulder"]] = left_arm, right_arm
    return result


def test_manual_control_drives_only_in_controller_mode():
    motors, arms, clock = FakeMotors(), FakeArms(), Clock()
    manual = ManualControl(motors, arms, clock)
    manual.update(False, values(1, 1), clock.now, 0)
    assert motors.calls == []
    clock.now += 0.05
    manual.update(True, values(1, 1), clock.now, 0)
    assert motors.calls[-1] == (1, 1)
    clock.now += 0.05
    manual.update(False, values(1, 1), clock.now, 0)  # back to voice mode: stop, arms at rest
    assert motors.calls[-1] == (0, 0)
    assert arms.rests == 1


def test_manual_control_stops_when_the_controller_goes_quiet():
    motors, arms, clock = FakeMotors(), FakeArms(), Clock()
    manual = ManualControl(motors, arms, clock)
    manual.update(True, values(1, 1), clock.now, 0)
    clock.now += config.CONTROLLER_TIMEOUT + 0.1
    manual.update(True, values(1, 1), clock.now - config.CONTROLLER_TIMEOUT - 0.1, 0)
    assert motors.calls[-1] == (0, 0)


def test_manual_control_pauses_before_reversing():
    motors, arms, clock = FakeMotors(), FakeArms(), Clock()
    manual = ManualControl(motors, arms, clock)
    manual.update(True, values(1, 1), clock.now, 0)
    clock.now += 0.05
    manual.update(True, values(-1, -1), clock.now, 0)
    clock.now += 0.05
    manual.update(True, values(-1, -1), clock.now, 0)
    assert motors.calls == [(1, 1), (0, 0), (-1, -1)]


def test_manual_control_moves_arms_and_rests_on_plus():
    motors, arms, clock = FakeMotors(), FakeArms(), Clock()
    manual = ManualControl(motors, arms, clock)
    manual.update(True, values(), clock.now, 0)
    clock.now += 0.1
    manual.update(True, values(right_arm=60), clock.now, 0)
    assert arms.angles["right_shoulder"] == config.SERVOS["right_shoulder"]["rest"] + 6
    clock.now += 0.05
    manual.update(True, values(), clock.now, 1)  # "+" was pressed
    assert arms.rests == 1


def test_manual_head_step():
    speeds = [0.0] * 6
    speeds[MANUAL_INDEX["head_pan"]] = -60
    assert manual_head_step({"head_pan": 55, "head_tilt": 90}, speeds, 10.0, 10.1, 0.1) == {"head_pan": 49}
    assert manual_head_step({"head_pan": 55, "head_tilt": 90}, speeds, 10.0, 11.0, 0.1) == {}  # stale


# --- mode switching and buttons ---

def test_toggle_mode_switches_and_says_so(channels):
    assert toggle_mode(channels) == "controller"
    assert channels.controller_mode.is_set()
    assert toggle_mode(channels) == "voice"
    assert not channels.controller_mode.is_set()
    said = [message["say"] for message in drain(channels.expr_q)]
    assert said == [config.MODE_SAY["controller"], config.MODE_SAY["voice"]]


def test_push_to_talk_is_the_talk_event_and_mode_button_is_mocked(channels, monkeypatch):
    monkeypatch.setattr(config, "MOCK_DEVICES", frozenset({"buttons"}))
    button = buttons.open_push_to_talk(channels)
    assert isinstance(button, buttons.TalkButton)
    channels.talk.set()
    assert button.is_pressed()
    assert buttons.open_mode_button(lambda: None) is None


# --- the evdev reader, against a fake input device ---

evdev = pytest.importorskip("evdev")


class FakeDevice:
    name = "Pro Controller"

    def __init__(self):
        self._read_fd, self._write_fd = os.pipe()
        self.fd = self._read_fd
        self.events = []
        self.keys = []

    def absinfo(self, code):
        return evdev.AbsInfo(value=0, min=-32767, max=32767, fuzz=0, flat=0, resolution=0)

    def active_keys(self):
        return self.keys

    def send(self, *events):
        self.events.extend(events)
        os.write(self._write_fd, b"x")

    def read(self):
        os.read(self._read_fd, 1024)
        events, self.events = self.events, []
        return events

    def close(self):
        os.close(self._read_fd)
        os.close(self._write_fd)


def test_evdev_gamepad_tracks_buttons_and_sticks():
    from walle.hw.gamepad import EvdevGamepad

    codes, E = evdev.ecodes.ecodes, evdev.InputEvent
    device = FakeDevice()
    device.keys = [codes[config.CONTROLLER_BUTTONS["wave"]]]  # held when the controller connects
    pad = EvdevGamepad(device)
    assert pad.pressed() == {"wave"}
    device.send(
        E(0, 0, evdev.ecodes.EV_KEY, codes[config.CONTROLLER_BUTTONS["talk"]], 1),
        E(0, 0, evdev.ecodes.EV_ABS, codes[config.CONTROLLER_AXES["drive_y"]], -32767),
    )
    pad.poll(0.1)
    assert pad.pressed() == {"wave", "talk"}
    assert pad.axis("drive_y") == -1
    pad.poll(0)  # nothing waiting: returns at once
    pad.close()
