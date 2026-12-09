"""Helpers shared by the processes."""

import logging
import multiprocessing
import queue
import signal
import threading
import time

from walle import config

LOG_FORMAT = "%(asctime)s.%(msecs)03d %(processName)-10s %(message)s"


def setup_logging():
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt="%H:%M:%S", force=True)


def watch_parent(estop, parent):
    """Set estop if the parent process dies, so a crashed main never leaves the wheels running."""

    def wait_for_parent():
        parent.join()
        if not estop.is_set():
            logging.getLogger(__name__).error("main process is gone; stopping")
            estop.set()

    thread = threading.Thread(target=wait_for_parent, daemon=True)
    thread.start()
    return thread


def setup_child(channels):
    """Run at the start of each child process."""
    setup_logging()
    # Only main handles Ctrl+C. It sets estop, and each child then shuts down cleanly.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    parent = multiprocessing.parent_process()
    if parent is not None:
        watch_parent(channels.estop, parent)


def report_ready(channels, name):
    logging.getLogger(__name__).info("%s ready", name)
    channels.ready_q.put(name)


def send_command(channels, actions):
    """Number a command and send it to motion. Motion and vision drop anything older, with no race.

    Brain sends spoken and typed commands this way, and the controller its gesture and stop buttons.
    """
    with channels.command_id.get_lock():
        channels.command_id.value += 1
        command = channels.command_id.value
    channels.action_q.put((command, actions))
    return command


def get_message(message_queue, timeout=config.TICK_SECONDS):
    """Return the next message, or None if nothing arrives before the timeout."""
    try:
        return message_queue.get(timeout=timeout)
    except queue.Empty:
        return None


def wait(seconds, should_stop, sleep=time.sleep, tick=config.TICK_SECONDS, clock=time.monotonic):
    """Wait until `seconds` have passed, checking should_stop() every tick.

    Returns False as soon as should_stop() is true. Timing follows the clock, not the sum of
    the sleeps, so it stays right when should_stop() itself takes time (an ultrasonic reading
    can wait up to 30 ms for its echo).
    """
    deadline = clock() + seconds
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            break
        if should_stop():
            return False
        sleep(min(tick, remaining))
    return not should_stop()


def play_keyframes(servos, frames, should_stop, sleep=time.sleep, clock=time.monotonic):
    """Move through (angles, seconds) frames. Returns False if stopped early."""
    for angles, seconds in frames:
        servos.move(angles)
        if not wait(seconds, should_stop, sleep, clock=clock):
            return False
    return True
