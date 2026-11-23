"""Motion process: runs actions in order with the wheels and arm servos.

Head gestures go to the vision process, which owns the head servos. Motion waits for
each gesture's length, so actions still run in the order they were given.
"""

import logging
import time
from typing import NamedTuple

from walle import config
from walle.hw.motor import open_motors
from walle.hw.servos import ServoGroup
from walle.procs.common import get_message, report_ready, setup_child, wait

log = logging.getLogger(__name__)

HEAD_ACTIONS = frozenset(config.HEAD_GESTURES)
ARM_ACTIONS = frozenset(config.ARM_GESTURES)
# A short routine built from the other actions. Step 8 refines it.
DANCE_ACTIONS = [
    {"type": "turn_left", "value": 45},
    {"type": "arms_up"},
    {"type": "turn_right", "value": 90},
    {"type": "nod"},
    {"type": "turn_left", "value": 45},
    {"type": "wave"},
]


class Wheels(NamedTuple):
    left: float
    right: float
    seconds: float


class Pose(NamedTuple):
    angles: dict
    seconds: float


class HeadGesture(NamedTuple):
    gesture: str
    seconds: float


def gesture_seconds(frames):
    return sum(seconds for _, seconds in frames)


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
        rest = {name: config.SERVOS[name]["rest"] for name in config.ARM_SERVOS}
        frames = [Pose(angles, seconds) for angles, seconds in config.ARM_GESTURES[kind]]
        return frames + [Pose(rest, config.ARM_SETTLE_SECONDS)]
    if kind == "dance":
        return plan_actions(DANCE_ACTIONS)
    raise ValueError(f"unknown action: {kind}")


def plan_actions(actions):
    """Turn actions into timed steps for the wheels, arms, and head."""
    return [step for action in actions for step in _plan_action(action)]


def run_plan(steps, motors, arms, send_head, should_stop, sleep=time.sleep):
    """Run steps in order. Returns False if stopped early. Always ends with wheels stopped."""
    try:
        for step in steps:
            if should_stop():
                return False
            if isinstance(step, Wheels):
                motors.drive(step.left, step.right)
            elif isinstance(step, Pose):
                arms.move(step.angles)
            else:
                send_head(step.gesture)
            if not wait(step.seconds, should_stop, sleep):
                return False
        return True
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
    setup_child()
    motors = open_motors()
    arms = ServoGroup(config.ARM_SERVOS)
    arms.rest()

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
            finished = run_plan(plan_actions(actions), motors, arms, channels.head_q.put, should_stop)
            if not finished:
                log.info("actions stopped early")
    finally:
        motors.close()
        arms.close()
        channels.head_q.cancel_join_thread()
        log.info("motion stopped")
