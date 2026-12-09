"""Queues and events shared by the processes."""

from dataclasses import dataclass
from typing import Any


@dataclass
class Channels:
    text_q: Any  # main → brain: typed text
    talk: Any  # main, controller → brain: push-to-talk, set while held (Enter on an empty line, or the A button)
    action_q: Any  # brain → motion: (command_id, actions to run in order)
    expr_q: Any  # brain → expression: {"state": ...} or {"say": ..., "mood": ...}
    head_q: Any  # motion → vision: (command_id, gesture), in action order; brain → vision: (None, gesture) for chat
    thinking: Any  # set by brain while the LLM runs; vision pauses tracking
    command_id: Any  # brain → motion, vision: number of the newest command; older ones stop
    estop: Any  # emergency stop and shutdown, for every process
    ready_q: Any  # each process → main: its name, once its hardware is ready
    fake_distance: Any  # main → motion: mock ultrasonic distance in cm, set with "!distance"; negative = clear
    controller_mode: Any  # main → all: set in controller mode (PiTFT button 17 or "!mode"), clear in voice mode
    manual: Any  # controller → motion, vision: wheel power and servo speeds, in walle.gamepad.MANUAL_FIELDS order
    manual_at: Any  # controller → motion, vision: time.monotonic() of its last update; stale means stop
    rest_requests: Any  # controller → motion, vision: counts presses of "+"; servos go to rest when it changes


def create_channels(context):
    """Create channels with a multiprocessing context, before starting the processes."""
    return Channels(
        ready_q=context.Queue(),
        talk=context.Event(),
        fake_distance=context.Value("d", -1.0),
        text_q=context.Queue(),
        action_q=context.Queue(),
        expr_q=context.Queue(),
        head_q=context.Queue(),
        thinking=context.Event(),
        command_id=context.Value("i", 0),
        estop=context.Event(),
        controller_mode=context.Event(),
        manual=context.Array("d", 6),
        manual_at=context.Value("d", 0.0),
        rest_requests=context.Value("i", 0),
    )
