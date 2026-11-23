"""Queues and events shared by the processes."""

from dataclasses import dataclass
from typing import Any


@dataclass
class Channels:
    text_q: Any  # main → brain: typed text
    talk: Any  # main → brain: keyboard push-to-talk, set while "held" (Enter on an empty line toggles it)
    action_q: Any  # brain → motion: (command_id, actions to run in order)
    expr_q: Any  # brain → expression: {"state": ...} or {"say": ..., "mood": ...}
    head_q: Any  # motion → vision: (command_id, gesture), in action order; brain → vision: (None, gesture) for chat
    thinking: Any  # set by brain while the LLM runs; vision pauses tracking
    command_id: Any  # brain → motion, vision: number of the newest command; older ones stop
    estop: Any  # emergency stop and shutdown, for every process
    ready_q: Any  # each process → main: its name, once its hardware is ready
    fake_distance: Any  # main → motion: mock ultrasonic distance in cm, set with "!distance"; negative = clear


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
    )
