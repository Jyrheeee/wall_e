"""Controller process: reads the Switch Pro Controller.

The A button is push-to-talk in both modes. In controller mode the left stick drives (the
teammate's 4-direction mapping), the right stick moves the head, L/R and ZL/ZR raise and lower
the arms, B/X/Y run nod, wave, and dance, minus stops, and plus puts the servos at rest.

This process owns no motors or servos: it writes wheel power and servo speeds to shared values
for motion and vision, and sends gestures and stop as numbered commands, like brain does.
"""

import logging
import time

from walle import config
from walle.gamepad import (
    GESTURE_BUTTONS, DriveLock, arm_velocity, head_velocity, manual_values,
)
from walle.procs.common import report_ready, send_command, setup_child

log = logging.getLogger(__name__)

STILL = manual_values((0, 0), (0, 0), (0, 0))


def controls(pad, lock, held):
    """Wheel power, head speeds, and arm speeds for the controller's current state."""
    zone = config.CONTROLLER_DEADZONE
    left, right = lock.update(pad.axis("drive_x"), pad.axis("drive_y"), "stop" in held, zone)
    head = head_velocity(pad.axis("head_x"), pad.axis("head_y"), zone, config.CONTROLLER_HEAD_SPEED,
                         config.PAN_SIGN, config.TILT_SIGN)
    arms = (
        arm_velocity("left_arm_up" in held, "left_arm_down" in held, config.CONTROLLER_ARM_SPEED),
        arm_velocity("right_arm_up" in held, "right_arm_down" in held, config.CONTROLLER_ARM_SPEED),
    )
    return manual_values((left * config.DRIVE_SPEED, right * config.DRIVE_SPEED), head, arms)


def button_commands(pressed_now):
    """Commands for buttons that were just pressed (controller mode only): gestures and stop."""
    commands = [[{"type": GESTURE_BUTTONS[name]}] for name in sorted(pressed_now) if name in GESTURE_BUTTONS]
    if "stop" in pressed_now:
        commands.append([{"type": "stop"}])
    return commands


class Controller:
    """Turns controller states into shared values and commands. Separate from run() for tests."""

    def __init__(self, channels, clock=time.monotonic):
        self._channels = channels
        self._clock = clock
        self._lock = DriveLock()
        self._held = frozenset()
        self._talking = False

    def update(self, pad):
        """Handle the controller's current state. pad is None while it is disconnected."""
        channels = self._channels
        held = pad.pressed() if pad is not None else frozenset()
        pressed_now, released = held - self._held, self._held - held
        self._held = held

        # A is push-to-talk in both modes. Only clear the event for a release we started, so
        # the keyboard's Enter keeps working alongside the controller.
        if "talk" in pressed_now:
            channels.talk.set()
            self._talking = True
        elif "talk" in released and self._talking:
            channels.talk.clear()
            self._talking = False

        if pad is not None and channels.controller_mode.is_set():
            for actions in button_commands(pressed_now):
                send_command(channels, actions)
            if "rest" in pressed_now:
                with channels.rest_requests.get_lock():
                    channels.rest_requests.value += 1
            values = controls(pad, self._lock, held)
        else:
            self._lock.release()  # entering controller mode needs a centered stick first
            values = STILL
        channels.manual[:] = values
        channels.manual_at.value = self._clock()

    def release(self):
        """Disconnected or stopping: let go of push-to-talk and stop all manual motion."""
        if self._talking:
            self._channels.talk.clear()
            self._talking = False
        self._held = frozenset()
        self._lock.release()
        self._channels.manual[:] = STILL


def run(channels):
    setup_child(channels)
    if config.CONTROLLER == "none":
        log.info("controller off (WALLE_CONTROLLER=none)")
        report_ready(channels, "controller")
        while not channels.estop.is_set():
            time.sleep(config.TICK_SECONDS)
        log.info("controller stopped")
        return

    from walle.hw.gamepad import open_gamepad

    controller = Controller(channels)
    pad = None
    next_try = 0.0
    warned = False
    report_ready(channels, "controller")
    try:
        while not channels.estop.is_set():
            if pad is None:
                controller.update(None)
                if time.monotonic() < next_try:
                    time.sleep(config.TICK_SECONDS)
                    continue
                try:
                    pad = open_gamepad()
                    log.info("controller connected: %s", pad.name)
                    warned = False
                except (ImportError, LookupError, OSError) as error:
                    if not warned:
                        log.info("controller not connected (%s); retrying every %.0f s",
                                 error, config.CONTROLLER_RECONNECT_SECONDS)
                        warned = True
                    next_try = time.monotonic() + config.CONTROLLER_RECONNECT_SECONDS
                continue
            try:
                pad.poll(config.TICK_SECONDS / 2)
            except OSError as error:
                log.warning("controller disconnected: %s", error)
                pad.close()
                pad = None
                controller.release()
                continue
            controller.update(pad)
    finally:
        controller.release()
        if pad is not None:
            pad.close()
        channels.action_q.cancel_join_thread()
        log.info("controller stopped")
