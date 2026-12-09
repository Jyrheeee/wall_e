"""Start the real processes with mock hardware and check commands flow through them."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from walle import config, stt
from walle.hw.audio import find_espeak

SPEED = f"{config.DRIVE_SPEED:.2f}"
FORWARD = f"wheels left=+{SPEED} right=+{SPEED}"

REPO_ROOT = Path(__file__).resolve().parents[2]


def wait_for(lines, text, timeout, start=0):
    """Wait until a line from index `start` on contains text."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(text in line for line in lines[start:]):
            return True
        time.sleep(0.05)
    return False


def seconds_between(first, second):
    """Seconds between two log lines that start with HH:MM:SS.mmm."""
    def seconds(line):
        hours, minutes, rest = line.split()[0].split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(rest)

    return seconds(second) - seconds(first)


class Robot:
    """walle.main running in a subprocess, with its output collected line by line."""

    def __init__(self, **env):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "walle.main"],
            cwd=REPO_ROOT,
            env={
                **os.environ,
                "WALLE_MOCK": "1",
                "WALLE_DISPLAY": "log",
                "WALLE_SPEECH": "log",
                "WALLE_MIC_BACKEND": "none",
                "WALLE_CAMERA": "none",
                "WALLE_CONTROLLER": "none",
                "PYTHONUNBUFFERED": "1",
                "PYTHONIOENCODING": "utf-8",
                **env,
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.lines = []
        self._reader = threading.Thread(target=lambda: self.lines.extend(self.process.stdout), daemon=True)
        self._reader.start()

    def send(self, line):
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def expect(self, text, timeout):
        assert wait_for(self.lines, text, timeout), "".join(self.lines)

    def wait_until_ready(self):
        for name in ("brain", "motion", "vision", "expression", "controller"):
            self.expect(f"{name} ready", 30)

    def quit(self):
        """Send quit and return the full output."""
        try:
            self.send("quit")
            assert self.process.wait(timeout=30) == 0
        finally:
            if self.process.poll() is None:
                self.process.kill()
        self._reader.join(timeout=5)
        return "".join(self.lines)


def assert_clean_shutdown(output):
    for name in ("brain", "motion", "vision", "expression", "controller"):
        assert f"{name} stopped" in output
    wheel_lines = [line for line in output.splitlines() if "wheels left=" in line]
    assert wheel_lines[-1].endswith("wheels left=+0.00 right=+0.00")
    assert "emergency stop" in output
    assert "terminating" not in output
    assert "Traceback" not in output


def test_command_flows_through_all_processes_and_estop_stops_them():
    robot = Robot()
    robot.wait_until_ready()

    # A new command replaces the current one: "stop" ends a 5-second drive right away.
    robot.send("go forward 5 seconds")
    robot.expect(FORWARD, 15)
    robot.send("stop")
    robot.expect("running ['stop']", 1)
    robot.expect("wheels left=+0.00 right=+0.00", 1)

    # Two commands sent together: "stop" must still cut the drive short.
    # Motion may start the drive for an instant before "stop" arrives, but must stop it right away.
    start = len(robot.lines)
    robot.send("go forward 5 seconds\nstop")
    assert wait_for(robot.lines, "heard 'stop'", 3, start=start), "".join(robot.lines)
    time.sleep(1)
    wheel_lines = [line for line in robot.lines[start:] if "wheels left=" in line]
    if wheel_lines and FORWARD in wheel_lines[0]:
        assert len(wheel_lines) >= 2, "".join(robot.lines)
        assert seconds_between(wheel_lines[0], wheel_lines[1]) < 0.2, "".join(robot.lines)
    assert not wheel_lines or wheel_lines[-1].rstrip().endswith("wheels left=+0.00 right=+0.00"), "".join(robot.lines)

    robot.send("turn left and dance")
    robot.expect(f"wheels left=-{SPEED} right=+{SPEED}", 15)
    robot.expect("running ['turn_left', 'dance']", 5)

    # "!mode" switches modes and says so; spoken and typed commands still work in controller mode.
    robot.send("!mode")
    robot.expect("say 'Controller mode'", 5)
    robot.send("!mode")
    robot.expect("say 'Voice mode'", 5)

    output = robot.quit()
    assert "actions stopped early" in output
    assert_clean_shutdown(output)


def test_ultrasonic_stops_forward_driving_near_an_obstacle():
    robot = Robot()
    robot.wait_until_ready()
    robot.send("!distance 10")
    robot.expect("mock ultrasonic: 10 cm", 5)
    robot.send("go forward 5 seconds and wave")
    robot.expect("stopped for an obstacle at 10 cm", 2)
    robot.expect("say 'Whoa, something is in my way.'", 2)

    robot.send("!distance")
    robot.expect("mock ultrasonic: clear", 5)
    robot.send("go forward 1 second")
    robot.expect("running ['forward']", 5)

    output = robot.quit()
    first_drive = output.index(FORWARD)
    obstacle = output.index("stopped for an obstacle")
    assert "servo right_shoulder=160" not in output[first_drive:obstacle]  # the wave was cancelled
    assert output.count("stopped for an obstacle") == 1
    assert_clean_shutdown(output)


def test_a_crashed_process_stops_everything_with_a_failure_code():
    # An invalid display setting makes the expression process fail at startup.
    robot = Robot(WALLE_DISPLAY="bogus")
    try:
        assert robot.process.wait(timeout=60) == 1
    finally:
        if robot.process.poll() is None:
            robot.process.kill()
    output = "".join(robot.lines)
    assert "expression stopped unexpectedly" in output
    for name in ("brain", "motion", "vision"):
        assert f"{name} stopped" in output


def test_spoken_command_flows_from_push_to_talk_to_motion(tmp_path):
    try:
        find_espeak()
        stt.find_whisper_cli()
        stt.find_whisper_model()
    except FileNotFoundError as error:
        pytest.skip(str(error))
    from walle.tests.eval_voice import synthesize

    speech = tmp_path / "speech.wav"
    stt.write_wav(speech, synthesize("Nod your head.", find_espeak()))
    robot = Robot(WALLE_MIC_BACKEND="file", WALLE_MIC_FILE=str(speech))
    robot.wait_until_ready()

    robot.send("")  # press push-to-talk
    robot.expect("display sound_waves", 5)
    robot.send("")  # release it
    robot.expect("display thinking_face", 5)
    robot.expect("voice: recorded", 30)
    robot.expect("running ['nod']", 5)
    robot.expect("servo head_tilt=75", 5)

    output = robot.quit()
    (voice_line,) = [line for line in output.splitlines() if "voice: recorded" in line]
    assert "nod your head" in voice_line.lower(), voice_line
    assert_clean_shutdown(output)



@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM is a hard kill on Windows")
def test_repeated_sigterm_still_shuts_down_cleanly():
    import signal

    robot = Robot()
    try:
        robot.wait_until_ready()
        robot.process.send_signal(signal.SIGTERM)
        time.sleep(0.05)
        robot.process.send_signal(signal.SIGTERM)  # a second one arrives during the shutdown
        assert robot.process.wait(timeout=30) == 0
    finally:
        if robot.process.poll() is None:
            robot.process.kill()
    robot._reader.join(timeout=5)
    assert_clean_shutdown("".join(robot.lines))
