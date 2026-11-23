"""Motion process: runs actions in order with the wheels and arm servos.

Head gestures go to the vision process, which owns the head servos. Motion waits for
each gesture's length, so actions still run in the order they were given. While driving
forward, the ultrasonic sensor stops the robot before it hits something.
"""

import logging
import time
from typing import NamedTuple

from walle import config
from walle.hw.motor import open_motors
from walle.hw.servos import ServoGroup
from walle.hw.ultrasonic import open_ultrasonic
from walle.procs.common import get_message, report_ready, setup_child, wait

log = logging.getLogger(__name__)

HEAD_ACTIONS = frozenset(config.HEAD_GESTURES)
ARM_ACTIONS = frozenset(config.ARM_GESTURES)
DONE, STOPPED, BLOCKED = "done", "stopped", "blocked"
OBSTACLE_SAY = "Whoa, something is in my way."


class Wheels(NamedTuple):
    """Set wheel power, then wait. Power stays on during later steps until the next Wheels step."""

    left: float
    right: float
    seconds: float


class Pose(NamedTuple):
    angles: dict
    seconds: float


class HeadGesture(NamedTuple):
    """Send a gesture to vision, then wait. A wait of 0 lets the gesture overlap the next steps."""

    gesture: str
    seconds: float


def gesture_seconds(frames):
    return sum(seconds for _, seconds in frames)


def _arm_rest():
    return {name: config.SERVOS[name]["rest"] for name in config.ARM_SERVOS}


def dance_steps():
    """Wiggle left and right while swinging the arms and looking around, then cheer with a nod.

    Each left wiggle is matched by a right wiggle of the same length, so the robot ends up
    facing the way it started.
    """
    speed = config.DRIVE_SPEED
    left_up = {"left_shoulder": config.DANCE_ARM_HIGH, "right_shoulder": config.DANCE_ARM_LOW}
    right_up = {"left_shoulder": config.DANCE_ARM_LOW, "right_shoulder": config.DANCE_ARM_HIGH}
    cheer = config.ARM_GESTURES["arms_up"][0][0]
    steps = [HeadGesture("look_around", 0)]
    for _ in range(config.DANCE_WIGGLES):
        steps += [
            Wheels(-speed, speed, 0),
            Pose(left_up, config.DANCE_WIGGLE_SECONDS),
            Wheels(speed, -speed, 0),
            Pose(right_up, config.DANCE_WIGGLE_SECONDS),
        ]
    steps += [Wheels(0, 0, 0), HeadGesture("nod", 0), Pose(cheer, 0.8), Pose(_arm_rest(), config.ARM_SETTLE_SECONDS)]
    return steps


def _plan_action(action):
    kind = action["type"]
    speed = config.DRIVE_SPEED
    stop = Wheels(0, 0, 0)
    if kind == "forward":
        return [Wheels(speed, speed, action["value"]), stop]
    if kind == "backward":
        return [Wheels(-speed, -speed, action["value"]), stop]
    if kind == "turn_left":
        return [Wheels(-speed, speed, action["value"] * config.TURN_SECONDS_PER_DEGREE), stop]
    if kind == "turn_right":
        return [Wheels(speed, -speed, action["value"] * config.TURN_SECONDS_PER_DEGREE), stop]
    if kind == "stop":
        return [stop]
    if kind in HEAD_ACTIONS:
        return [HeadGesture(kind, gesture_seconds(config.HEAD_GESTURES[kind]))]
    if kind in ARM_ACTIONS:
        frames = [Pose(angles, seconds) for angles, seconds in config.ARM_GESTURES[kind]]
        return frames + [Pose(_arm_rest(), config.ARM_SETTLE_SECONDS)]
    if kind == "dance":
        return dance_steps()
    raise ValueError(f"unknown action: {kind}")


def plan_actions(actions):
    """Turn actions into timed steps for the wheels, arms, and head."""
    return [step for action in actions for step in _plan_action(action)]


class ObstacleGuard:
    """Checks the ultrasonic sensor at most once per interval while driving forward."""

    def __init__(self, sensor, clock=time.monotonic):
        self._sensor = sensor
        self._clock = clock
        self.reset()

    def reset(self):
        self._close_readings = 0
        self._read_at = None
        self._blocked = False
        self.distance = None

    def blocked(self):
        """True once enough readings in a row are closer than STOP_DISTANCE_CM."""
        now = self._clock()
        if self._read_at is not None and now - self._read_at < config.ULTRASONIC_INTERVAL:
            return self._blocked
        self._read_at = now
        self.distance = self._sensor.distance_cm()
        # No echo (None) means nothing is in range.
        if self.distance is not None and self.distance < config.STOP_DISTANCE_CM:
            self._close_readings += 1
        else:
            self._close_readings = 0
        self._blocked = self._close_readings >= config.ULTRASONIC_CONFIRM_READINGS
        return self._blocked


def _drives_forward(step):
    return isinstance(step, Wheels) and step.left > 0 and step.right > 0


def run_plan(steps, motors, arms, send_head, should_stop, obstacle=None, sleep=time.sleep):
    """Run steps in order. Returns DONE, STOPPED (interrupt or e-stop), or BLOCKED (obstacle ahead).

    Always ends with the wheels stopped and the arms at rest.
    """
    try:
        for step in steps:
            if should_stop():
                return STOPPED
            watch_obstacle = obstacle is not None and _drives_forward(step)
            if watch_obstacle:
                obstacle.reset()
            if isinstance(step, Wheels):
                motors.drive(step.left, step.right)
            elif isinstance(step, Pose):
                arms.move(step.angles)
            else:
                send_head(step.gesture)

            hit = []

            def stop_or_obstacle():
                if should_stop():
                    return True
                if watch_obstacle and obstacle.blocked():
                    hit.append(True)
                    return True
                return False

            if not wait(step.seconds, stop_or_obstacle, sleep):
                return BLOCKED if hit else STOPPED
        return DONE
    finally:
        motors.stop()
        arms.rest()


def _newest_actions(action_q, actions):
    """Skip commands that were replaced before they started."""
    while True:
        newer = get_message(action_q, timeout=0)
        if newer is None:
            return actions
        actions = newer


def run(channels):
    setup_child(channels)
    motors = open_motors()
    arms = ServoGroup(config.ARM_SERVOS)
    arms.rest()
    sensor = open_ultrasonic(channels)
    obstacle = ObstacleGuard(sensor)

    def should_stop():
        return channels.estop.is_set() or channels.interrupt.is_set()

    report_ready(channels, "motion")
    try:
        while not channels.estop.is_set():
            actions = get_message(channels.action_q)
            if actions is None:
                continue
            channels.interrupt.clear()
            actions = _newest_actions(channels.action_q, actions)
            log.info("running %s", [action["type"] for action in actions])
            result = run_plan(plan_actions(actions), motors, arms, channels.head_q.put, should_stop, obstacle)
            if result == STOPPED:
                log.info("actions stopped early")
            elif result == BLOCKED:
                log.info("stopped for an obstacle at %.0f cm", obstacle.distance)
                channels.expr_q.put({"say": OBSTACLE_SAY, "mood": "curious"})
    finally:
        motors.close()
        arms.close()
        sensor.close()
        channels.head_q.cancel_join_thread()
        channels.expr_q.cancel_join_thread()
        log.info("motion stopped")
