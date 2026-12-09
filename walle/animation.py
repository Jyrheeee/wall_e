"""Animated PiTFT symbols: which frames each animation shows and for how long.

Pure data and timing, no drawing: walle/hw/display.py draws each Frame once at startup and
then only copies the ready frames to the screen, so animating costs almost no CPU.
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Frame:
    """One picture of a symbol.

    eyes: 1 open, 0 closed (faces). mouth: 0 closed, 1 wide open (faces, while talking).
    phase: position in a looping motion, 0 to 1 (sound bars, bobbing, twinkling).
    """

    symbol: str
    eyes: float = 1.0
    mouth: float = 0.0
    phase: float = 0.0


# Faces with a mouth move it while the robot speaks; other symbols keep their own animation.
TALKING_SYMBOLS = frozenset({"smile", "sad_face", "plain_line"})

BLINK = ((0.4, 0.05), (0.0, 0.08), (0.4, 0.05))  # (eyes, seconds): closing, closed, opening
# (mouth, seconds): opens and closes through in-between frames so the motion looks smooth.
TALK = ((0.0, 0.09), (0.4, 0.05), (0.75, 0.05), (1.0, 0.09), (0.75, 0.05), (0.4, 0.05))


def _loop(symbol, frames, seconds):
    """A smooth loop: `frames` evenly spaced phases over `seconds`."""
    return tuple((Frame(symbol, phase=index / frames), seconds / frames) for index in range(frames))


def _blinking(symbol, open_seconds):
    """Eyes stay open for each of open_seconds, then blink. Uneven gaps look less mechanical."""
    frames = []
    for seconds in open_seconds:
        frames.append((Frame(symbol), seconds))
        frames.extend((Frame(symbol, eyes=eyes), blink) for eyes, blink in BLINK)
    return tuple(frames)


def _talking(symbol):
    return tuple((Frame(symbol, mouth=mouth), seconds) for mouth, seconds in TALK)


def _thinking(symbol, dot_seconds, rounds):
    """Thought dots fill in one by one (none, one, two, three) like a typing indicator, and the eyes
    blink after a few rounds. phase is the number of dots shown, divided by 4."""
    frames = []
    for _ in range(rounds):
        frames.extend((Frame(symbol, phase=count / 4), dot_seconds) for count in range(4))
    frames.extend((Frame(symbol, eyes=eyes, phase=0.75), seconds) for eyes, seconds in BLINK)
    return tuple(frames)


def _bounce(symbol, frames, seconds, rest):
    """Hop once over `seconds`, then rest."""
    hop = tuple((Frame(symbol, phase=index / frames), seconds / frames) for index in range(frames))
    return hop + ((Frame(symbol), rest),)


IDLE_ANIMATIONS = {
    "sound_waves": _loop("sound_waves", 8, 0.8),
    "question_mark": _loop("question_mark", 10, 1.5),
    "thinking_face": _thinking("thinking_face", 0.35, 3),
    "exclamation_mark": _bounce("exclamation_mark", 6, 0.4, 0.9),
    "stars": _loop("stars", 10, 2.0),
    "smile": _blinking("smile", (2.6, 3.4, 0.25)),  # the last gap makes a double blink
    "plain_line": _blinking("plain_line", (3.0, 2.2)),
    "sad_face": _blinking("sad_face", (3.6, 2.8)),
}


def view(symbol, speaking):
    """What to show: (symbol, talking). Only faces with a mouth have a talking animation."""
    return symbol, bool(speaking) and symbol in TALKING_SYMBOLS


def animation(symbol, talking=False):
    """The (Frame, seconds) pairs that loop for a symbol."""
    if symbol not in IDLE_ANIMATIONS:
        raise ValueError(f"unknown symbol: {symbol}")
    if talking and symbol in TALKING_SYMBOLS:
        return _talking(symbol)
    return IDLE_ANIMATIONS[symbol]


def frame_index(durations, elapsed):
    """Index of the frame showing `elapsed` seconds into a looping animation."""
    total = sum(durations)
    if total <= 0:
        return 0
    remaining = elapsed % total
    for index, seconds in enumerate(durations):
        if remaining < seconds:
            return index
        remaining -= seconds
    return len(durations) - 1  # only reached through rounding


def wave(phase, offset=0.0):
    """0 to 1 and back once per phase cycle, smoothly. offset shifts it (in cycles)."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * (phase + offset))
