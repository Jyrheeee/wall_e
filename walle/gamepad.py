"""Controller mode logic: turns stick and button states into robot motion. Pure, no hardware.

The controller process writes the result into shared values (MANUAL_FIELDS); motion applies the
wheels and arms, and vision the head, because each process owns its own hardware.
"""

# Order of the values in channels.manual: wheel power, then degrees per second for each servo.
MANUAL_FIELDS = ("left", "right", "head_pan", "head_tilt", "left_shoulder", "right_shoulder")
MANUAL_INDEX = {name: index for index, name in enumerate(MANUAL_FIELDS)}

# Buttons that run a gesture as a command, like a spoken one.
GESTURE_BUTTONS = {"nod": "nod", "wave": "wave", "dance": "dance"}


def deadzone(value, zone):
    """Ignore small stick movements around the center."""
    return 0.0 if abs(value) < zone else value


def drive_command(x, y, zone):
    """Wheel directions (left, right), each -1, 0, or 1, for the left stick.

    The teammate's mapping: whichever axis is pushed further wins, so the robot only drives
    straight or turns in place, at full power. y is negative when the stick is pushed up.
    """
    x, y = deadzone(x, zone), deadzone(y, zone)
    if x == 0 and y == 0:
        return (0, 0)
    if abs(y) >= abs(x):
        return (1, 1) if y < 0 else (-1, -1)
    return (-1, 1) if x < 0 else (1, -1)


class DriveLock:
    """Keeps the wheels still until the left stick has been centered.

    That happens at the start, after switching to controller mode, and after the stop button,
    so a stick that is already pushed doesn't drive off by surprise (as in the teammate's code).
    """

    def __init__(self):
        self.armed = False

    def release(self):
        self.armed = False

    def update(self, x, y, stop_pressed, zone):
        if stop_pressed:
            self.armed = False
        elif not self.armed and deadzone(x, zone) == 0 and deadzone(y, zone) == 0:
            self.armed = True
        return drive_command(x, y, zone) if self.armed else (0, 0)


def head_velocity(x, y, zone, speed, pan_sign, tilt_sign):
    """Degrees per second for (pan, tilt): the head looks the way the right stick points.

    pan_sign and tilt_sign are config.PAN_SIGN and TILT_SIGN, which say which way a larger angle
    turns the camera. y is positive when the stick is pulled down, which looks down.
    """
    return (deadzone(x, zone) * speed * pan_sign, deadzone(y, zone) * speed * tilt_sign)


def arm_velocity(up, down, speed):
    """Degrees per second for one arm: up while L/R is held, down while ZL/ZR is held."""
    return speed * (int(bool(up)) - int(bool(down)))


def step_angles(angles, velocities, seconds):
    """Angles moved by velocities (degrees per second) over `seconds`. Still servos are left out."""
    return {name: angles[name] + speed * seconds for name, speed in velocities.items() if speed}


def is_fresh(updated_at, now, timeout):
    """True while the controller process has checked in within `timeout` seconds."""
    return 0 <= now - updated_at <= timeout


def manual_values(drive, head, arms):
    """Pack wheel power (left, right), head speeds (pan, tilt), and arm speeds (left, right)."""
    return [*drive, *head, *arms]
