import multiprocessing

import pytest

from walle import config
from walle.hw.ultrasonic import MockUltrasonic
from walle.procs.motion import (
    BLOCKED,
    DONE,
    STOPPED,
    HeadGesture,
    ObstacleGuard,
    Pose,
    Wheels,
    dance_steps,
    plan_actions,
    run_plan,
)

SPEED = config.DRIVE_SPEED
ARM_REST = {name: config.SERVOS[name]["rest"] for name in config.ARM_SERVOS}


class FakeSensor:
    def __init__(self, distances):
        self.distances = list(distances)
        self.reads = 0

    def distance_cm(self):
        self.reads += 1
        return self.distances.pop(0) if self.distances else None


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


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

    def move(self, angles):
        self.moves.append(angles)

    def glide(self, angles, speed, should_stop, sleep=None, clock=None):
        self.moves.append(angles)
        return True

    def rest(self):
        pass


def wheel_seconds(steps):
    """Seconds spent turning left (negative) or right (positive), following how long each power lasts."""
    turning, power = 0.0, (0, 0)
    for step in steps:
        if isinstance(step, Wheels):
            power = (step.left, step.right)
        if power[0] < 0 < power[1]:
            turning -= step.seconds
        elif power[1] < 0 < power[0]:
            turning += step.seconds
    return turning


def test_dance_ends_facing_the_starting_direction():
    steps = dance_steps()
    assert wheel_seconds(steps) == pytest.approx(0)
    assert any(isinstance(step, Wheels) and step.left != step.right for step in steps)


def test_dance_never_drives_forward_and_ends_stopped_and_at_rest():
    steps = dance_steps()
    assert not any(isinstance(step, Wheels) and step.left > 0 and step.right > 0 for step in steps)
    wheels = [step for step in steps if isinstance(step, Wheels)]
    assert wheels[-1] == Wheels(0, 0, 0)
    assert steps[-1] == Pose(ARM_REST, config.ARM_SETTLE_SECONDS)


def test_dance_moves_the_head_without_waiting_for_it():
    gestures = [step for step in dance_steps() if isinstance(step, HeadGesture)]
    assert [step.gesture for step in gestures] == ["look_around", "nod"]
    assert all(step.seconds == 0 for step in gestures)


def test_dance_swings_arms_in_turn():
    poses = [step.angles for step in dance_steps() if isinstance(step, Pose)]
    assert poses[0]["left_shoulder"] > poses[0]["right_shoulder"]
    assert poses[1]["left_shoulder"] < poses[1]["right_shoulder"]


def test_plan_uses_the_dance():
    assert plan_actions([{"type": "dance"}]) == dance_steps()


def test_guard_needs_readings_in_a_row():
    clock = FakeClock()
    guard = ObstacleGuard(FakeSensor([15, 50, 15, 15]), clock)
    results = []
    for _ in range(4):
        results.append(guard.blocked())
        clock.sleep(config.ULTRASONIC_INTERVAL)
    assert results == [False, False, False, True]
    assert guard.distance == 15


def test_guard_treats_no_echo_as_clear():
    clock = FakeClock()
    guard = ObstacleGuard(FakeSensor([None, None, None]), clock)
    for _ in range(3):
        assert not guard.blocked()
        clock.sleep(config.ULTRASONIC_INTERVAL)


def test_guard_pings_at_most_once_per_interval():
    clock = FakeClock()
    sensor = FakeSensor([15] * 10)
    guard = ObstacleGuard(sensor, clock)
    for _ in range(5):
        guard.blocked()
        clock.sleep(config.ULTRASONIC_INTERVAL / 5)
    assert sensor.reads == 1


def test_guard_reset_forgets_old_readings():
    clock = FakeClock()
    guard = ObstacleGuard(FakeSensor([15, 50, 15]), clock)
    guard.blocked()
    guard.reset()
    assert not guard.blocked()  # reads 50


def run_with_obstacle(actions, distances):
    clock = FakeClock()
    motors, arms = FakeMotors(), FakeArms()
    guard = ObstacleGuard(FakeSensor(distances), clock)
    result = run_plan(plan_actions(actions), motors, arms, lambda g: None, lambda: False, guard, sleep=clock.sleep, clock=clock)
    return result, motors, clock


def test_forward_stops_for_an_obstacle_and_cancels_the_rest():
    result, motors, clock = run_with_obstacle(
        [{"type": "forward", "value": 5}, {"type": "turn_left", "value": 90}], [50, 50, 50, 10, 10]
    )
    assert result == BLOCKED
    assert motors.calls == [(SPEED, SPEED), (0, 0)]
    assert clock.now < 1


def test_forward_runs_fully_when_the_way_is_clear():
    result, motors, clock = run_with_obstacle([{"type": "forward", "value": 2}], [])
    assert result == DONE
    assert clock.now == pytest.approx(2)


@pytest.mark.parametrize(
    "action",
    [{"type": "backward", "value": 2}, {"type": "turn_left", "value": 90}, {"type": "dance"}],
)
def test_obstacle_only_matters_when_driving_forward(action):
    result, _, _ = run_with_obstacle([action], [5] * 1000)
    assert result == DONE


def test_interrupt_wins_over_obstacle_check():
    clock = FakeClock()
    guard = ObstacleGuard(FakeSensor([5] * 100), clock)
    result = run_plan(plan_actions([{"type": "forward", "value": 3}]), FakeMotors(), FakeArms(),
                      lambda g: None, lambda: True, guard, sleep=clock.sleep, clock=clock)
    assert result == STOPPED


def test_mock_ultrasonic_reads_the_shared_distance():
    shared = multiprocessing.get_context("spawn").Value("d", -1.0)
    sensor = MockUltrasonic(shared)
    assert sensor.distance_cm() is None
    shared.value = 12.5
    assert sensor.distance_cm() == 12.5
