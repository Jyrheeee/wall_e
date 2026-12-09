"""PiTFT on the robot's body. Only the expression process uses this.

Symbols are drawn on an off-screen pygame surface, then shown in a laptop window or
written to the PiTFT framebuffer, so the Pi doesn't need a desktop. Symbols are animated
(walle/animation.py): every frame is drawn once at startup, so playing an animation only
copies ready frames to the screen.
"""

import logging
import math
import os
import time

from walle import config
from walle.animation import Frame, animation, frame_index, view, wave

log = logging.getLogger(__name__)

BACKGROUND = (15, 15, 15)
FOREGROUND = (255, 190, 40)  # WALL-E yellow
SYMBOLS = (
    "sound_waves", "thinking_face", "question_mark", "smile", "stars", "exclamation_mark", "sad_face",
    "plain_line",
)
# Thought dots of the thinking face: small dots in a row in the top right corner (shares of the screen).
THOUGHT_DOTS = ((0.80, 0.13), (0.87, 0.13), (0.94, 0.13))
THOUGHT_DOT_RADIUS = 0.5  # in line widths


def _pygame():
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame

    return pygame


def _draw_eyes(pygame, surface, width, height, radius, openness, shift=(0, 0)):
    """Round eyes; openness 1 is a full circle, 0 a closed slit. shift moves both (pixels)."""
    for x in (0.35, 0.65):
        center = (int(width * x + shift[0]), int(height * 0.35 + shift[1]))
        if openness >= 1:
            pygame.draw.circle(surface, FOREGROUND, center, radius)
            continue
        eye_height = max(radius * 0.5, radius * 2 * openness)
        rect = pygame.Rect(0, 0, radius * 2, eye_height)
        rect.center = center
        pygame.draw.ellipse(surface, FOREGROUND, rect)


def _draw_lidded_eye(pygame, surface, center, radius):
    """A round eye with only its top trimmed by a gently curved lid, like a thoughtful half-squint.

    The lid sags a little in the middle (rounded downward) and is level from side to side; a lid
    that dips toward the nose reads as angry.
    """
    pygame.draw.circle(surface, FOREGROUND, center, radius)
    x, y = center
    lid = []
    for index in range(33):
        t = index / 16 - 1  # -1 at the outer edge (left), 1 at the nose side
        height = 0.42 + 0.16 * t * t  # share of the radius above the center: a shallow ∪ curve
        # Spanning 0.9 of the radius, the lid meets the eye's edge at a clear angle, so the
        # corners come out clean instead of as thin slivers.
        lid.append((x + t * radius * 0.9, y - radius * height))
    top = y - radius - 2
    pygame.draw.polygon(surface, BACKGROUND, lid + [(lid[-1][0], top), (lid[0][0], top)])


def _draw_crescent(pygame, surface, center, radii, thickness):
    """A crescent lying on its back like a frown (︵): thickest in the middle, with rounded ends.

    Drawn as overlapping circles along the arc, each a little smaller toward the ends, so the
    edges stay smooth and both ends come out round.
    """
    steps = 64
    for index in range(steps + 1):
        angle = math.pi * (0.1 + 0.8 * index / steps)
        point = (center[0] + radii[0] * math.cos(angle), center[1] - radii[1] * math.sin(angle))
        size = thickness * (0.55 + 0.45 * math.sin(angle))
        pygame.draw.circle(surface, FOREGROUND, point, size / 2)


def _draw_character(pygame, surface, character, width, height, rise=0.0, tilt=0.0):
    """Draw a big character in the middle, raised by `rise` pixels and tilted by `tilt` degrees."""
    font = pygame.font.Font(None, int(height * 0.9))
    text = font.render(character, True, FOREGROUND)
    if tilt:
        text = pygame.transform.rotozoom(text, tilt, 1.0)
    surface.blit(text, text.get_rect(center=(width // 2, height // 2 - rise)))


def _arc_points(center, radii, start, end, steps=32):
    """Points on an elliptical arc. Angles are counterclockwise from the right."""
    points = []
    for index in range(steps + 1):
        angle = start + (end - start) * index / steps
        points.append((center[0] + radii[0] * math.cos(angle), center[1] - radii[1] * math.sin(angle)))
    return points


def _draw_curve(pygame, surface, points, width):
    """Draw a smooth thick line through the points, with round ends."""
    pygame.draw.lines(surface, FOREGROUND, False, points, width)
    for point in points:
        pygame.draw.circle(surface, FOREGROUND, point, width / 2)


def _open_outline(curve, other_side):
    """A closed mouth outline: along `curve`, then back along `other_side`. Both share their end
    points (the mouth corners), so the corners stay pointed and joined at every opening."""
    return curve + other_side[::-1][1:]


def _draw_mouth(pygame, surface, center, radii, start, end, width, opening):
    """A curved mouth. When open, its other lip moves from the curve toward the straight line
    between the corners, so the corners never move."""
    curve = _arc_points(center, radii, start, end)
    if opening > 0:
        (x0, y0), (x1, y1) = curve[0], curve[-1]
        last = len(curve) - 1
        lip = []
        for index, (x, y) in enumerate(curve):
            chord = (x0 + (x1 - x0) * index / last, y0 + (y1 - y0) * index / last)
            lip.append((x + (chord[0] - x) * 0.9 * opening, y + (chord[1] - y) * 0.9 * opening))
        curve = _open_outline(curve, lip)
    _draw_curve(pygame, surface, curve, width)


def _draw_flat_mouth(pygame, surface, center, half_width, width, opening):
    """A straight mouth that opens into a lens: both lips bow apart from the same corners."""
    if opening <= 0:
        _draw_curve(pygame, surface, [(center[0] - half_width, center[1]), (center[0] + half_width, center[1])], width)
        return
    half_width *= 1 - 0.25 * opening  # an open mouth draws in a little at the sides
    bulge = half_width * 0.45 * opening
    steps = 32
    upper, lower = [], []
    for index in range(steps + 1):
        x = center[0] - half_width + 2 * half_width * index / steps
        rise = bulge * math.sin(math.pi * index / steps)
        upper.append((x, center[1] - rise))
        lower.append((x, center[1] + rise))
    _draw_curve(pygame, surface, _open_outline(upper, lower), width)


def _draw_star(pygame, surface, center, radius):
    points = []
    for index in range(10):
        angle = math.pi / 2 + index * math.pi / 5
        length = radius if index % 2 == 0 else radius * 0.45
        points.append((center[0] + length * math.cos(angle), center[1] - length * math.sin(angle)))
    pygame.draw.polygon(surface, FOREGROUND, points)


def render_frame(surface, frame):
    """Draw one animation frame (walle.animation.Frame) filling the surface."""
    pygame = _pygame()
    width, height = surface.get_size()
    line = max(4, height // 20)
    surface.fill(BACKGROUND)
    symbol = frame.symbol

    if symbol == "question_mark":
        # Bobs up and down and rocks a little, like it's pondering.
        rise = (wave(frame.phase) - 0.5) * height * 0.1
        tilt = 6 * math.sin(2 * math.pi * frame.phase)
        _draw_character(pygame, surface, "?", width, height, rise, tilt)
    elif symbol == "thinking_face":
        # A half-squinting left eye and a round right eye, a small crescent mouth, and thought dots
        # that fill in one by one in the top right corner.
        radius = line * 2
        if frame.eyes >= 1:
            _draw_lidded_eye(pygame, surface, (int(width * 0.35), int(height * 0.35)), radius)
            pygame.draw.circle(surface, FOREGROUND, (int(width * 0.65), int(height * 0.35)), radius)
        else:
            _draw_eyes(pygame, surface, width, height, radius, frame.eyes)
        _draw_crescent(pygame, surface, (width * 0.5, height * 0.69), (width * 0.08, height * 0.08), line * 0.9)
        for index, (dot_x, dot_y) in enumerate(THOUGHT_DOTS):
            if index < round(frame.phase * 4):
                pygame.draw.circle(surface, FOREGROUND, (width * dot_x, height * dot_y), line * THOUGHT_DOT_RADIUS)
    elif symbol == "exclamation_mark":
        _draw_character(pygame, surface, "!", width, height, rise=math.sin(math.pi * frame.phase) * height * 0.1)
    elif symbol == "smile":
        _draw_eyes(pygame, surface, width, height, line * 2, frame.eyes)
        center = (width * 0.5, height * 0.55)
        radii = (width * 0.2, height * 0.2)
        _draw_mouth(pygame, surface, center, radii, math.pi * 1.1, math.pi * 1.9, line, frame.mouth)
    elif symbol == "sad_face":
        _draw_eyes(pygame, surface, width, height, line * 2, frame.eyes)
        center = (width * 0.5, height * 0.82)
        radii = (width * 0.2, height * 0.2)
        _draw_mouth(pygame, surface, center, radii, math.pi * 0.1, math.pi * 0.9, line, frame.mouth)
    elif symbol == "plain_line":
        _draw_eyes(pygame, surface, width, height, line * 2, frame.eyes)
        _draw_flat_mouth(pygame, surface, (width * 0.5, height * 0.68), width * 0.18, line, frame.mouth)
    elif symbol == "stars":
        # Each star grows and shrinks a third of a cycle after the previous one.
        stars = ((0.3, 0.45, 0.22), (0.68, 0.35, 0.16), (0.65, 0.72, 0.12))
        for index, (x, y, size) in enumerate(stars):
            twinkle = 0.7 + 0.3 * wave(frame.phase, index / 3)
            _draw_star(pygame, surface, (width * x, height * y), height * size * twinkle)
    elif symbol == "sound_waves":
        # Bars rise and fall out of step, tallest in the middle, like a level meter.
        envelope = (0.55, 0.8, 1.0, 0.8, 0.55)
        bar = width * 0.08
        for index, scale in enumerate(envelope):
            bar_height = scale * (0.25 + 0.45 * wave(frame.phase, index * 0.23))
            x = width * 0.5 + (index - 2) * bar * 1.8 - bar / 2
            rect = pygame.Rect(x, height * (0.5 - bar_height / 2), bar, height * bar_height)
            pygame.draw.rect(surface, FOREGROUND, rect, border_radius=int(bar / 2))
    else:
        raise ValueError(f"unknown symbol: {symbol}")


def render_symbol(surface, symbol):
    """Draw a symbol's resting frame filling the surface."""
    render_frame(surface, Frame(symbol))


def rgb565(rgb_bytes):
    """Convert packed RGB888 bytes to little-endian RGB565 bytes for the framebuffer."""
    import numpy

    pixels = numpy.frombuffer(rgb_bytes, dtype=numpy.uint8).reshape(-1, 3).astype(numpy.uint16)
    packed = ((pixels[:, 0] >> 3) << 11) | ((pixels[:, 1] >> 2) << 5) | (pixels[:, 2] >> 3)
    return packed.astype("<u2").tobytes()


class LogDisplay:
    """Logs the symbol instead of drawing it."""

    def show(self, symbol, talking=False):
        log.info("display %s%s", symbol, " (talking)" if talking else "")

    def pump(self):
        pass

    def close(self):
        pass


class _SurfaceDisplay:
    """Plays animations. Subclasses turn the drawn surface into output data and show it."""

    def __init__(self):
        self._pygame = _pygame()
        self._pygame.font.init()
        self._surface = self._pygame.Surface(config.PITFT_SIZE)
        self._ready_frames = {}
        self._animations = {}
        started = time.monotonic()
        for symbol in SYMBOLS:
            for talking in (False, True):
                key = view(symbol, talking)
                if key not in self._animations:
                    steps = animation(*key)
                    frames = tuple(self._prepare(frame) for frame, _ in steps)
                    self._animations[key] = (frames, tuple(seconds for _, seconds in steps))
        log.info("display: %d frames ready in %.1f s", len(self._ready_frames), time.monotonic() - started)
        self._playing = None
        self._started_at = 0.0
        self._index = 0

    def _prepare(self, frame):
        if frame not in self._ready_frames:
            render_frame(self._surface, frame)
            self._ready_frames[frame] = self._convert()
        return self._ready_frames[frame]

    def show(self, symbol, talking=False):
        key = view(symbol, talking)
        if key not in self._animations:
            raise ValueError(f"unknown symbol: {symbol}")
        log.info("display %s%s", symbol, " (talking)" if key[1] else "")
        self._playing = self._animations[key]
        self._started_at = time.monotonic()
        self._index = 0
        self._output(self._playing[0][0])

    def pump(self):
        """Show the next frame when it's due. Call this often (every loop)."""
        if self._playing is None:
            return
        frames, durations = self._playing
        index = frame_index(durations, time.monotonic() - self._started_at)
        if index != self._index:
            self._index = index
            self._output(frames[index])

    def close(self):
        self._pygame.quit()


class WindowDisplay(_SurfaceDisplay):
    """Shows the PiTFT image in a laptop window, scaled up."""

    def __init__(self):
        super().__init__()
        self._pygame.display.init()
        width, height = config.PITFT_SIZE
        self._window = self._pygame.display.set_mode((width * config.WINDOW_SCALE, height * config.WINDOW_SCALE))
        self._pygame.display.set_caption("WALL-E PiTFT")

    def _convert(self):
        return self._surface.copy()

    def _output(self, image):
        self._pygame.transform.scale(image, self._window.get_size(), self._window)
        self._pygame.display.flip()

    def pump(self):
        # The window must handle events or the OS marks it as not responding.
        self._pygame.event.pump()
        super().pump()


class FramebufferDisplay(_SurfaceDisplay):
    """Writes the image straight to the PiTFT framebuffer (fb0 on the Pi, RGB565)."""

    def __init__(self):
        self._data = None
        self._written_at = 0.0
        super().__init__()

    def _convert(self):
        surface = self._surface
        if config.PITFT_UPSIDE_DOWN:
            # Turned once per frame at startup, so playback costs nothing extra.
            surface = self._pygame.transform.flip(surface, True, True)
        return rgb565(self._pygame.image.tobytes(surface, "RGB"))

    def _output(self, data):
        self._data = data
        self._write()

    def _write(self):
        with open(config.PITFT_FRAMEBUFFER, "r+b") as framebuffer:
            framebuffer.write(self._data)
        self._written_at = time.monotonic()

    def pump(self):
        super().pump()
        # Console text can draw over the image, so write it again every so often.
        if self._data is not None and time.monotonic() - self._written_at >= config.PITFT_REDRAW_SECONDS:
            self._write()


def open_display():
    if config.DISPLAY == "log":
        return LogDisplay()
    if config.DISPLAY == "window":
        return WindowDisplay()
    if config.DISPLAY == "framebuffer":
        return FramebufferDisplay()
    raise ValueError(f'WALLE_DISPLAY must be "window", "framebuffer", or "log", not {config.DISPLAY!r}')
