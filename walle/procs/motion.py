"""Motion process: runs actions in order with the wheels and arm servos.

Head gestures go to the vision process, which owns the head servos. Motion waits for
each gesture's length, so actions still run in the order they were given. While driving
forward, the ultrasonic sensor stops the robot before it hits something.
"""

import logging
import time
from typing import NamedTuple

from walle import config
from walle.gamepad import MANUAL_INDEX, is_fresh, step_angles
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


def run_plan(steps, motors, arms, send_head, should_stop, obstacle=None, sleep=time.sleep, clock=time.monotonic):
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
            seconds = step.seconds
            if isinstance(step, Wheels):
                motors.drive(step.left, step.right)
            elif isinstance(step, Pose):
                # Glide to the pose, then hold it for whatever is left of the step.
                began = clock()
                if not arms.glide(step.angles, config.ARM_SPEED, should_stop, sleep, clock):
                    return STOPPED
                seconds = max(0.0, step.seconds - (clock() - began))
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

            if not wait(seconds, stop_or_obstacle, sleep, clock=clock):
                return BLOCKED if hit else STOPPED
        return DONE
    finally:
        motors.stop()
        arms.rest()


class ManualControl:
    """Applies controller-mode driving and arm moves between commands.

    A command (spoken, typed, or a controller gesture button) takes over the wheels and arms while
    it runs; manual control resumes after it. The wheels stop whenever the controller process's
    updates go stale, so a crashed or disconnected controller never leaves the robot driving.
    """

    def __init__(self, motors, arms, clock=time.monotonic):
        self._motors = motors
        self._arms = arms
        self._clock = clock
        self._active = False
        self._rests = None
        self._wheels = (0.0, 0.0)
        self._last = clock()

    def update(self, mode_on, values, updated_at, rest_requests):
        now = self._clock()
        seconds = min(now - self._last, 0.1)
        self._last = now
        if not mode_on:
            if self._active:
                self._drive(0.0, 0.0)
                self._arms.rest()
                self._active = False
            self._rests = rest_requests
            return
        self._active = True
        if rest_requests != self._rests:
            if self._rests is not None:
                self._arms.rest()
            self._rests = rest_requests
        if not is_fresh(updated_at, now, config.CONTROLLER_TIMEOUT):
            self._drive(0.0, 0.0)
            return
        wheels = (values[MANUAL_INDEX["left"]], values[MANUAL_INDEX["right"]])
        if self._reverses(wheels):
            # Like the teammate's code: stop for a tick before reversing a wheel.
            wheels = (0.0, 0.0)
        self._drive(*wheels)
        speeds = {name: values[MANUAL_INDEX[name]] for name in config.ARM_SERVOS}
        moved = step_angles(self._arms.angles, speeds, seconds)
        if moved:
            self._arms.move(moved, quiet=True)

    def _reverses(self, wheels):
        return any(old * new < 0 for old, new in zip(self._wheels, wheels))

    def _drive(self, left, right):
        self._wheels = (left, right)
        self._motors.drive(left, right)

    def after_command(self):
        """A command just ran and left the wheels stopped."""
        self._wheels = (0.0, 0.0)
        self._last = self._clock()


def latest_command(message, get_next, latest_id, stopped):
    """Skip commands that were replaced before they started.

    Brain numbers each command before putting it in the queue, so when the number has moved
    on, a newer command is still on its way through the queue: wait for it.
    """
    command, actions = message
    while command != latest_id() and not stopped():
        newer = get_next()
        if newer is not None:
            command, actions = newer
    return command, actions


def run(channels):
    setup_child(channels)
    motors = arms = sensor = None

    try:
        # Open inside the try, so devices already opened are released if a later one fails.
        motors = open_motors()
        arms = ServoGroup(config.ARM_SERVOS)
        arms.rest()
        sensor = open_ultrasonic(channels)
        obstacle = ObstacleGuard(sensor)
        manual = ManualControl(motors, arms)
        report_ready(channels, "motion")
        while not channels.estop.is_set():
            message = get_message(channels.action_q)
            if message is None:
                manual.update(channels.controller_mode.is_set(), channels.manual[:],
                              channels.manual_at.value, channels.rest_requests.value)
                continue
            command, actions = latest_command(
                message, lambda: get_message(channels.action_q), lambda: channels.command_id.value,
                channels.estop.is_set,
            )

            def should_stop():
                return channels.estop.is_set() or channels.command_id.value != command

            def send_head(gesture):
                channels.head_q.put((command, gesture))

            log.info("running %s", [action["type"] for action in actions])
            result = run_plan(plan_actions(actions), motors, arms, send_head, should_stop, obstacle)
            if result == STOPPED:
                log.info("actions stopped early")
            elif result == BLOCKED:
                log.info("stopped for an obstacle at %.0f cm", obstacle.distance)
                channels.expr_q.put({"say": OBSTACLE_SAY, "mood": "curious"})
            manual.after_command()
    finally:
        for device in (motors, arms, sensor):
            if device is not None:
                device.close()
        channels.head_q.cancel_join_thread()
        channels.expr_q.cancel_join_thread()
        log.info("motion stopped")
