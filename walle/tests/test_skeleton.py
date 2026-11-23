import threading

import pytest

from walle import config
from walle.hw.motor import MockMotors, clamp_speed
from walle.hw.servos import ServoGroup, channel_angle, clamp_angle
from walle.procs.brain import handle_text
from walle.procs.common import play_keyframes, wait, watch_parent
from walle.procs.expression import Face
from walle.procs.motion import DONE, STOPPED, HeadGesture, Pose, Wheels, plan_actions, run_plan
from walle.llm.rules import fallback_reply

SPEED = config.DRIVE_SPEED
ARM_REST = {name: config.SERVOS[name]["rest"] for name in config.ARM_SERVOS}


class RecordingBoard:
    def __init__(self):
        self.writes = []

    def set_angle(self, channel, angle):
        self.writes.append((channel, angle))


class FakeMotors:
    def __init__(self):
        self.calls = []

    def drive(self, left, right):
        self.calls.append((left, right))

    def stop(self):
        self.calls.append((0, 0))


class FakeArms:
    def __init__(self):
        self.moves = []
        self.rested = 0

    def move(self, angles):
        self.moves.append(angles)

    def rest(self):
        self.rested += 1


def stop_after(checks):
    """should_stop() that turns true after a number of checks."""
    count = {"n": 0}

    def should_stop():
        count["n"] += 1
        return count["n"] > checks

    return should_stop


def test_plan_drives_then_stops():
    assert plan_actions([{"type": "forward", "value": 3}]) == [Wheels(SPEED, SPEED, 3), Wheels(0, 0, 0)]
    assert plan_actions([{"type": "backward", "value": 2}]) == [Wheels(-SPEED, -SPEED, 2), Wheels(0, 0, 0)]


def test_plan_turn_time_comes_from_config():
    steps = plan_actions([{"type": "turn_right", "value": 90}])
    assert steps == [Wheels(SPEED, -SPEED, 90 * config.TURN_SECONDS_PER_DEGREE), Wheels(0, 0, 0)]
    assert plan_actions([{"type": "turn_left", "value": 45}])[0].left == -SPEED


def test_plan_keeps_action_order():
    steps = plan_actions([{"type": "turn_left", "value": 90}, {"type": "nod"}, {"type": "wave"}])
    kinds = [type(step).__name__ for step in steps]
    assert kinds[:3] == ["Wheels", "Wheels", "HeadGesture"]
    assert set(kinds[3:]) == {"Pose"}


def test_plan_head_gesture_lasts_as_long_as_its_keyframes():
    (step,) = plan_actions([{"type": "nod"}])
    assert step == HeadGesture("nod", sum(seconds for _, seconds in config.HEAD_GESTURES["nod"]))


@pytest.mark.parametrize("gesture", sorted(config.ARM_GESTURES))
def test_plan_arm_gestures_return_to_rest(gesture):
    steps = plan_actions([{"type": gesture}])
    assert steps[-1] == Pose(ARM_REST, config.ARM_SETTLE_SECONDS)


def test_plan_stop_only_stops_wheels():
    assert plan_actions([{"type": "stop"}]) == [Wheels(0, 0, 0)]


def test_plan_rejects_unknown_action():
    with pytest.raises(ValueError):
        plan_actions([{"type": "fly"}])


def test_run_plan_runs_every_step():
    motors, arms, head = FakeMotors(), FakeArms(), []
    steps = plan_actions([{"type": "forward", "value": 1}, {"type": "nod"}, {"type": "point"}])
    assert run_plan(steps, motors, arms, head.append, lambda: False, sleep=lambda s: None) == DONE
    assert motors.calls[:2] == [(SPEED, SPEED), (0, 0)]
    assert head == ["nod"]
    assert arms.moves == [{"right_shoulder": 90}, ARM_REST]


def test_run_plan_stops_wheels_and_rests_arms_when_interrupted():
    motors, arms = FakeMotors(), FakeArms()
    steps = plan_actions([{"type": "forward", "value": 5}, {"type": "wave"}])
    assert run_plan(steps, motors, arms, lambda g: None, stop_after(3), sleep=lambda s: None) == STOPPED
    assert motors.calls == [(SPEED, SPEED), (0, 0)]
    assert arms.moves == []
    assert arms.rested == 1


def test_wait_ticks_until_done():
    sleeps = []
    assert wait(0.12, lambda: False, sleep=sleeps.append, tick=0.05)
    assert sleeps == pytest.approx([0.05, 0.05, 0.02])


def test_wait_returns_early_on_stop():
    sleeps = []
    assert not wait(10, stop_after(2), sleep=sleeps.append, tick=0.05)
    assert len(sleeps) == 2


def test_watch_parent_sets_estop_when_the_parent_dies():
    class Parent:
        def __init__(self):
            self.dead = threading.Event()

        def join(self):
            self.dead.wait()

    parent, estop = Parent(), threading.Event()
    thread = watch_parent(estop, parent)
    assert not estop.wait(0.1)
    parent.dead.set()
    thread.join(timeout=2)
    assert estop.is_set()


def test_play_keyframes_stops_early():
    arms = FakeArms()
    frames = [({"right_shoulder": 160}, 1), ({"right_shoulder": 120}, 1)]
    assert not play_keyframes(arms, frames, stop_after(1), sleep=lambda s: None)
    assert arms.moves == [{"right_shoulder": 160}]


@pytest.mark.parametrize("name, angle, expected", [("head_pan", 10, 30), ("head_pan", 200, 150), ("head_tilt", 89.6, 90)])
def test_clamp_angle(name, angle, expected):
    assert clamp_angle(name, angle) == expected


def test_inverted_servo_flips_channel_angle():
    assert channel_angle("right_shoulder", 30) == 150
    assert channel_angle("left_shoulder", 30) == 30


def test_servo_group_writes_its_channels_once_per_change():
    board = RecordingBoard()
    arms = ServoGroup(config.ARM_SERVOS, board=board)
    arms.move({"right_shoulder": 160})
    arms.move({"right_shoulder": 160})
    arms.rest()
    right = config.SERVOS["right_shoulder"]["channel"]
    left = config.SERVOS["left_shoulder"]["channel"]
    assert board.writes == [(right, 20), (left, 0), (right, 180)]


def test_servo_group_refuses_servos_owned_by_another_process():
    head = ServoGroup(config.HEAD_SERVOS, board=RecordingBoard())
    with pytest.raises(ValueError):
        head.move({"left_shoulder": 90})
    with pytest.raises(ValueError):
        ServoGroup(["tail"], board=RecordingBoard())


def test_mock_motors_clamp_speed():
    assert clamp_speed(3) == 1.0
    assert clamp_speed(-3) == -1.0
    MockMotors().drive(2, -2)


def test_face_shows_state_then_mood():
    face = Face()
    assert face.symbol() == "plain_line"
    assert face.apply({"state": "listening"}) == "sound_waves"
    assert face.apply({"state": "thinking"}) == "question_mark"
    assert face.apply({"say": "Hi!", "mood": "happy"}) == "smile"
    assert face.apply({"state": "idle"}) == "smile"
    assert face.apply({"say": "Hmm", "mood": "angry"}) == "plain_line"


class FakeBrain:
    def __init__(self, reply, thinking):
        self.reply = reply
        self.thinking = thinking
        self.thinking_during_ask = None

    def ask(self, text):
        self.thinking_during_ask = self.thinking.is_set()
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_handle_text_runs_commands_without_thinking():
    thinking = threading.Event()
    reply = {"say": "", "actions": [{"type": "stop"}], "mood": "neutral", "calc": ""}
    brain, expressions, actions = FakeBrain(reply, thinking), [], []
    handle_text("stop", brain, expressions.append, actions.append, thinking)
    assert brain.thinking_during_ask is False
    assert expressions == [{"say": "", "mood": "neutral"}, {"state": "idle"}]
    assert actions == [[{"type": "stop"}]]


def test_handle_text_shows_thinking_while_the_llm_runs():
    thinking = threading.Event()
    reply = {"say": "Hi!", "actions": [], "mood": "happy", "calc": ""}
    brain, expressions, actions = FakeBrain(reply, thinking), [], []
    handle_text("how are you?", brain, expressions.append, actions.append, thinking)
    assert brain.thinking_during_ask is True
    assert not thinking.is_set()
    assert expressions == [{"state": "thinking"}, {"say": "Hi!", "mood": "happy"}, {"state": "idle"}]
    assert actions == []


def test_handle_text_clears_thinking_after_an_error():
    thinking = threading.Event()
    with pytest.raises(RuntimeError):
        handle_text("how are you?", FakeBrain(RuntimeError(), thinking), print, print, thinking)
    assert not thinking.is_set()


def test_handle_text_sends_unsure_reply_with_head_shake():
    thinking = threading.Event()
    actions = []
    handle_text("what is love?", FakeBrain(fallback_reply(), thinking), lambda m: None, actions.append, thinking)
    assert actions == [[{"type": "shake_head"}]]
