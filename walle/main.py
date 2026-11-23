"""Start the robot: python -m walle.main

Type a command and press Enter, or press Enter on an empty line to start talking and again
to stop (keyboard push-to-talk). Type "quit" or press Ctrl+C for an emergency stop and exit.
"""

import logging
import multiprocessing
import queue
import signal
import sys
import threading
import time

from walle.channels import create_channels
from walle.hw.servos import init_board
from walle.procs import brain, expression, motion, vision
from walle.procs.common import setup_logging

log = logging.getLogger("walle.main")

PROCESSES = {"brain": brain.run, "expression": expression.run, "motion": motion.run, "vision": vision.run}
QUIT_WORDS = frozenset({"q", "quit", "exit", "estop"})
JOIN_SECONDS = 5
READY_SECONDS = 60


def _raise_keyboard_interrupt(signum, frame):
    raise KeyboardInterrupt


def _watch_processes(processes, estop):
    """If any process dies, stop everything so the robot doesn't keep half-running."""
    while not estop.is_set():
        for process in processes:
            if not process.is_alive():
                log.error("%s stopped unexpectedly (exit %s); stopping everything. Press Enter.",
                          process.name, process.exitcode)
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


def _read_keyboard(channels):
    print('Type a command, press Enter on an empty line to start or stop talking, or type "quit".', flush=True)
    while not channels.estop.is_set():
        line = sys.stdin.readline()
        if not line:
            return
        text = line.strip()
        if text.lower() in QUIT_WORDS:
            return
        if channels.estop.is_set():
            return
        if not text:
            # Keyboard push-to-talk: the first empty line "presses" the button, the next releases it.
            if channels.talk.is_set():
                channels.talk.clear()
            else:
                channels.talk.set()
            continue
        channels.text_q.put(text)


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
    setup_logging()
    # Windows only supports spawn. Using it on Linux too keeps both platforms the same.
    context = multiprocessing.get_context("spawn")
    channels = create_channels(context)
    init_board()

    processes = [context.Process(target=run, args=(channels,), name=name) for name, run in PROCESSES.items()]
    for process in processes:
        process.start()
    signal.signal(signal.SIGTERM, _raise_keyboard_interrupt)
    threading.Thread(target=_watch_processes, args=(processes, channels.estop), daemon=True).start()

    try:
        if _wait_until_ready(channels):
            _read_keyboard(channels)
    except KeyboardInterrupt:
        pass
    finally:
        log.info("emergency stop")
        _shutdown(processes, channels)
    log.info("all processes stopped")


if __name__ == "__main__":
    main()
