import threading

import pytest

from walle import config
from walle.hw.motor import MockMotors, clamp_speed
from walle.hw.servos import ServoGroup, channel_angle, clamp_angle
from walle.procs.brain import handle_text
from walle.procs.common import play_keyframes, wait, watch_parent
from walle.procs.expression import Face
from walle.main import toggle_talk
from walle.procs.motion import DONE, STOPPED, HeadGesture, Pose, Wheels, latest_command, plan_actions, run_plan
from walle.procs.vision import is_current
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


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_run_plan_runs_every_step():
    motors, arms, head, clock = FakeMotors(), FakeArms(), [], FakeClock()
    steps = plan_actions([{"type": "forward", "value": 1}, {"type": "nod"}, {"type": "point"}])
    assert run_plan(steps, motors, arms, head.append, lambda: False, sleep=clock.sleep, clock=clock) == DONE
    assert motors.calls[:2] == [(SPEED, SPEED), (0, 0)]
    assert head == ["nod"]
    assert arms.moves == [{"right_shoulder": 90}, ARM_REST]


def test_run_plan_stops_wheels_and_rests_arms_when_interrupted():
    motors, arms, clock = FakeMotors(), FakeArms(), FakeClock()
    steps = plan_actions([{"type": "forward", "value": 5}, {"type": "wave"}])
    assert run_plan(steps, motors, arms, lambda g: None, stop_after(3), sleep=clock.sleep, clock=clock) == STOPPED
    assert motors.calls == [(SPEED, SPEED), (0, 0)]
    assert arms.moves == []
    assert arms.rested == 1


def test_wait_ticks_until_done():
    clock, sleeps = FakeClock(), []

    def sleep(seconds):
        sleeps.append(seconds)
        clock.sleep(seconds)

    assert wait(0.12, lambda: False, sleep=sleep, tick=0.05, clock=clock)
    assert sleeps == pytest.approx([0.05, 0.05, 0.02])


def test_wait_returns_early_on_stop():
    clock, sleeps = FakeClock(), []

    def sleep(seconds):
        sleeps.append(seconds)
        clock.sleep(seconds)

    assert not wait(10, stop_after(2), sleep=sleep, tick=0.05, clock=clock)
    assert len(sleeps) == 2


def test_wait_counts_time_spent_checking():
    # Each check takes 30 ms, like an ultrasonic reading with no echo. The wait must still end on time.
    clock = FakeClock()

    def slow_check():
        clock.sleep(0.03)
        return False

    assert wait(2.0, slow_check, sleep=clock.sleep, tick=0.05, clock=clock)
    assert clock.now == pytest.approx(2.0, abs=0.04)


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


def test_fake_distance_is_refused_with_the_real_sensor(monkeypatch, capsys):
    from walle import config
    from walle.main import _set_fake_distance

    class Shared:
        value = -1.0

    channels = type("Channels", (), {"fake_distance": Shared()})()
    monkeypatch.setattr(config, "MOCK_DEVICES", frozenset({"motors"}))
    _set_fake_distance(channels, "!distance 5")
    assert channels.fake_distance.value == -1.0
    assert "real HC-SR04" in capsys.readouterr().out

    monkeypatch.setattr(config, "MOCK_DEVICES", config.MOCKABLE_DEVICES)
    _set_fake_distance(channels, "!distance 5")
    assert channels.fake_distance.value == 5.0


def test_play_keyframes_stops_early():
    arms = FakeArms()
    frames = [({"right_shoulder": 160}, 1), ({"right_shoulder": 120}, 1)]
    clock = FakeClock()
    assert not play_keyframes(arms, frames, stop_after(1), sleep=clock.sleep, clock=clock)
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


def run_text(text, reply, thinking=None):
    thinking = thinking or threading.Event()
    brain, expressions, actions, gestures = FakeBrain(reply, thinking), [], [], []
    handle_text(text, brain, expressions.append, actions.append, gestures.append, thinking)
    return brain, expressions, actions, gestures


def test_handle_text_runs_commands_without_thinking():
    reply = {"say": "", "actions": [{"type": "stop"}], "mood": "neutral", "calc": ""}
    brain, expressions, actions, gestures = run_text("stop", reply)
    assert brain.thinking_during_ask is False
    assert expressions == [{"say": "", "mood": "neutral"}, {"state": "idle"}]
    assert actions == [[{"type": "stop"}]]
    assert gestures == []


def test_handle_text_shows_thinking_while_the_llm_runs():
    thinking = threading.Event()
    reply = {"say": "Hi!", "actions": [], "mood": "happy", "calc": ""}
    brain, expressions, actions, gestures = run_text("how are you?", reply, thinking)
    assert brain.thinking_during_ask is True
    assert not thinking.is_set()
    assert expressions == [{"state": "thinking"}, {"say": "Hi!", "mood": "happy"}, {"state": "idle"}]
    assert actions == [] and gestures == []


def test_handle_text_clears_thinking_after_an_error():
    thinking = threading.Event()
    with pytest.raises(RuntimeError):
        handle_text("how are you?", FakeBrain(RuntimeError(), thinking), print, print, print, thinking)
    assert not thinking.is_set()


def test_chat_head_shake_does_not_interrupt_motion():
    _, _, actions, gestures = run_text("what is love?", fallback_reply())
    assert actions == []
    assert gestures == [[{"type": "shake_head"}]]


def test_math_nod_does_not_interrupt_motion():
    reply = {"say": "84", "actions": [{"type": "nod"}], "mood": "happy", "calc": "12 * 7"}
    _, _, actions, gestures = run_text("what is 12 times 7", reply)
    assert actions == []
    assert gestures == [[{"type": "nod"}]]


def test_spoken_gesture_command_still_interrupts():
    reply = {"say": "", "actions": [{"type": "nod"}], "mood": "neutral", "calc": ""}
    _, _, actions, gestures = run_text("nod your head", reply)
    assert actions == [[{"type": "nod"}]]
    assert gestures == []


def test_latest_command_waits_for_a_newer_command_still_in_the_queue():
    queued = [None, (2, [{"type": "stop"}])]
    command, actions = latest_command(
        (1, [{"type": "forward", "value": 5}]), lambda: queued.pop(0), lambda: 2, lambda: False
    )
    assert (command, actions) == (2, [{"type": "stop"}])


def test_latest_command_runs_the_current_command_right_away():
    def no_more():
        raise AssertionError("shouldn't read the queue")

    assert latest_command((3, ["a"]), no_more, lambda: 3, lambda: False) == (3, ["a"])


def test_latest_command_gives_up_on_estop():
    assert latest_command((1, ["a"]), lambda: None, lambda: 2, lambda: True) == (1, ["a"])


@pytest.mark.parametrize(
    "command, latest, expected",
    [(None, 5, True), (5, 5, True), (4, 5, False)],
)
def test_gesture_is_current(command, latest, expected):
    assert is_current(command, latest) is expected


def test_toggle_talk_follows_the_user_not_the_event():
    talk = threading.Event()
    talking = toggle_talk(talk, False)
    assert talking and talk.is_set()
    talk.clear()  # the recording hit its time limit
    talking = toggle_talk(talk, talking)  # the user's "release" Enter
    assert not talking and not talk.is_set()
    talking = toggle_talk(talk, talking)
    assert talking and talk.is_set()
