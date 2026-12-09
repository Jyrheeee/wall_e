"""Start the robot: python -m walle.main

Type a command and press Enter, or press Enter on an empty line to start talking and again
to stop (keyboard push-to-talk). "!mode" switches between voice and controller mode, like the
top PiTFT button. Type "quit" or press Ctrl+C for an emergency stop and exit.

Under systemd there is no keyboard: the robot runs until the e-stop button, SIGTERM
(systemctl stop), or a crashed process sets estop.
"""

import logging
import multiprocessing
import queue
import signal
import sys
import threading
import time

from walle import config
from walle.channels import create_channels
from walle.hw.buttons import open_estop_button, open_mode_button
from walle.hw.servos import init_board
from walle.procs import brain, controller, expression, motion, vision
from walle.procs.common import setup_logging

log = logging.getLogger("walle.main")

PROCESSES = {
    "brain": brain.run, "expression": expression.run, "motion": motion.run, "vision": vision.run,
    "controller": controller.run,
}
QUIT_WORDS = frozenset({"q", "quit", "exit", "estop"})
JOIN_SECONDS = 5
READY_SECONDS = 60


def _raise_keyboard_interrupt(signum, frame):
    raise KeyboardInterrupt


def _watch_processes(processes, estop, crashed):
    """If any process dies, stop everything so the robot doesn't keep half-running."""
    while not estop.is_set():
        for process in processes:
            if not process.is_alive():
                log.error("%s stopped unexpectedly (exit %s); stopping everything", process.name, process.exitcode)
                crashed.set()
                estop.set()
                return
        time.sleep(0.5)


def _wait_until_ready(channels):
    """Wait for every process to report ready. Returns False if one doesn't in time.

    Reading the keyboard first would also block process startup on Windows: a child can't
    start while main has a pending read on the stdin pipe it inherits.
    """
    waiting = set(PROCESSES)
    deadline = time.monotonic() + READY_SECONDS
    while waiting and not channels.estop.is_set():
        if time.monotonic() > deadline:
            log.error("not ready after %ss: %s", READY_SECONDS, ", ".join(sorted(waiting)))
            return False
        try:
            waiting.discard(channels.ready_q.get(timeout=0.5))
        except queue.Empty:
            pass
    return not waiting


def toggle_talk(talk, talking):
    """Keyboard push-to-talk: the first empty line "presses" the button, the next releases it.

    The toggle follows what the user pressed, not the event: when a recording ends at its time
    limit, brain clears the event, and the user's next Enter must still count as the release.
    Returns the new state.
    """
    talking = not talking
    if talking:
        talk.set()
    else:
        talk.clear()
    return talking


def toggle_mode(channels):
    """Switch between voice mode and controller mode, and say which one is on. Returns its name."""
    if channels.controller_mode.is_set():
        channels.controller_mode.clear()
        mode = "voice"
    else:
        channels.controller_mode.set()
        mode = "controller"
    log.info("%s mode", mode)
    channels.expr_q.put({"say": config.MODE_SAY[mode]})
    return mode


def _read_keyboard(channels):
    """Read typed commands until "quit" (which sets estop) or the end of input (which doesn't)."""
    print('Type a command, press Enter on an empty line to start or stop talking, "!mode" to switch '
          'modes, or type "quit".', flush=True)
    talking = False
    while not channels.estop.is_set():
        line = sys.stdin.readline()
        if not line:
            return  # no keyboard, as under systemd: keep running until estop
        text = line.strip()
        if text.lower() in QUIT_WORDS:
            channels.estop.set()
            return
        if channels.estop.is_set():
            return
        if not text:
            talking = toggle_talk(channels.talk, talking)
            continue
        if text.startswith("!distance"):
            _set_fake_distance(channels, text)
            continue
        if text.lower() == "!mode":
            toggle_mode(channels)
            continue
        channels.text_q.put(text)


def _set_fake_distance(channels, text):
    """"!distance 15" puts an obstacle 15 cm ahead of the mock ultrasonic sensor; "!distance" clears it."""
    if not config.is_mock("ultrasonic"):
        print("!distance only works with the mock sensor; the real HC-SR04 is in use.", flush=True)
        return
    value = text[len("!distance"):].strip()
    try:
        channels.fake_distance.value = float(value) if value else -1.0
    except ValueError:
        print('Use "!distance 15" for an obstacle at 15 cm, or "!distance" to clear it.', flush=True)
        return
    print(f"mock ultrasonic: {value + ' cm' if value else 'clear'}", flush=True)


def _shutdown(processes, channels):
    channels.estop.set()
    channels.text_q.cancel_join_thread()
    for process in processes:
        process.join(JOIN_SECONDS)
        if process.is_alive():
            log.warning("%s didn't stop in %ss; terminating it", process.name, JOIN_SECONDS)
            process.terminate()
            process.join()


def main():
    """Run the robot. Returns 0 after e-stop, quit, or SIGTERM, and 1 if a process crashed
    or didn't start, so systemd's Restart=on-failure restarts only real failures."""
    setup_logging()
    # Windows only supports spawn. Using it on Linux too keeps both platforms the same.
    context = multiprocessing.get_context("spawn")
    channels = create_channels(context)
    init_board()

    processes = [context.Process(target=run, args=(channels,), name=name) for name, run in PROCESSES.items()]
    for process in processes:
        process.start()
    signal.signal(signal.SIGTERM, _raise_keyboard_interrupt)
    crashed = threading.Event()
    threading.Thread(target=_watch_processes, args=(processes, channels.estop, crashed), daemon=True).start()

    estop_button = mode_button = None
    failed_to_start = False
    try:
        ready = _wait_until_ready(channels)
        failed_to_start = not ready and not channels.estop.is_set()
        if ready:
            estop_button = open_estop_button(channels.estop)
            mode_button = open_mode_button(lambda: toggle_mode(channels))
            threading.Thread(target=_read_keyboard, args=(channels,), daemon=True).start()
            # Poll instead of estop.wait(): a process killed while waiting on a shared Event
            # makes every later estop.set() in the other processes hang.
            while not channels.estop.is_set():
                time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        # A second Ctrl+C or SIGTERM must not cut the shutdown short: the children would be left
        # without stopping their motors or turning off the servo pulses.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        log.info("emergency stop")
        _shutdown(processes, channels)
        for button in (estop_button, mode_button):
            if button is not None:
                button.close()
    log.info("all processes stopped")
    return 1 if crashed.is_set() or failed_to_start else 0


if __name__ == "__main__":
    sys.exit(main())
