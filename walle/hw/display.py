"""PiTFT on the robot's body. Only the expression process uses this.

Symbols are drawn on an off-screen pygame surface, then shown in a laptop window or
written to the PiTFT framebuffer, so the Pi doesn't need a desktop.
"""

import logging
import math
import os
import time

from walle import config

log = logging.getLogger(__name__)

BACKGROUND = (15, 15, 15)
FOREGROUND = (255, 190, 40)  # WALL-E yellow
SYMBOLS = (
    "sound_waves", "question_mark", "smile", "stars", "exclamation_mark", "sad_face", "plain_line",
)


def _pygame():
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame

    return pygame


def _draw_eyes(pygame, surface, width, height, radius):
    for x in (0.35, 0.65):
        pygame.draw.circle(surface, FOREGROUND, (int(width * x), int(height * 0.35)), radius)


def _draw_character(pygame, surface, character, width, height):
    font = pygame.font.Font(None, int(height * 0.9))
    text = font.render(character, True, FOREGROUND)
    surface.blit(text, text.get_rect(center=(width // 2, height // 2)))


def _draw_curve(pygame, surface, center, radii, start, end, width):
    """Draw a smooth thick arc with round ends. Angles are counterclockwise from the right."""
    steps = 32
    points = []
    for index in range(steps + 1):
        angle = start + (end - start) * index / steps
        points.append((center[0] + radii[0] * math.cos(angle), center[1] - radii[1] * math.sin(angle)))
    pygame.draw.lines(surface, FOREGROUND, False, points, width)
    for point in points:
        pygame.draw.circle(surface, FOREGROUND, point, width / 2)


def _draw_star(pygame, surface, center, radius):
    points = []
    for index in range(10):
        angle = math.pi / 2 + index * math.pi / 5
        length = radius if index % 2 == 0 else radius * 0.45
        points.append((center[0] + length * math.cos(angle), center[1] - length * math.sin(angle)))
    pygame.draw.polygon(surface, FOREGROUND, points)


def render_symbol(surface, symbol):
    """Draw a symbol filling the surface."""
    pygame = _pygame()
    width, height = surface.get_size()
    line = max(4, height // 20)
    surface.fill(BACKGROUND)

    if symbol == "question_mark":
        _draw_character(pygame, surface, "?", width, height)
    elif symbol == "exclamation_mark":
        _draw_character(pygame, surface, "!", width, height)
    elif symbol == "smile":
        _draw_eyes(pygame, surface, width, height, line * 2)
        center = (width * 0.5, height * 0.55)
        _draw_curve(pygame, surface, center, (width * 0.2, height * 0.2), math.pi * 1.1, math.pi * 1.9, line)
    elif symbol == "sad_face":
        _draw_eyes(pygame, surface, width, height, line * 2)
        center = (width * 0.5, height * 0.82)
        _draw_curve(pygame, surface, center, (width * 0.2, height * 0.2), math.pi * 0.1, math.pi * 0.9, line)
    elif symbol == "plain_line":
        _draw_eyes(pygame, surface, width, height, line * 2)
        y = int(height * 0.68)
        pygame.draw.line(surface, FOREGROUND, (width * 0.32, y), (width * 0.68, y), line)
    elif symbol == "stars":
        for x, y, size in ((0.3, 0.45, 0.22), (0.68, 0.35, 0.16), (0.65, 0.72, 0.12)):
            _draw_star(pygame, surface, (width * x, height * y), height * size)
    elif symbol == "sound_waves":
        heights = (0.2, 0.45, 0.7, 0.45, 0.2)
        bar = width * 0.08
        for index, bar_height in enumerate(heights):
            x = width * 0.5 + (index - 2) * bar * 1.8 - bar / 2
            rect = pygame.Rect(x, height * (0.5 - bar_height / 2), bar, height * bar_height)
            pygame.draw.rect(surface, FOREGROUND, rect, border_radius=int(bar / 2))
    else:
        raise ValueError(f"unknown symbol: {symbol}")


def rgb565(rgb_bytes):
    """Convert packed RGB888 bytes to little-endian RGB565 bytes for the framebuffer."""
    import numpy

    pixels = numpy.frombuffer(rgb_bytes, dtype=numpy.uint8).reshape(-1, 3).astype(numpy.uint16)
    packed = ((pixels[:, 0] >> 3) << 11) | ((pixels[:, 1] >> 2) << 5) | (pixels[:, 2] >> 3)
    return packed.astype("<u2").tobytes()


class LogDisplay:
    """Logs the symbol instead of drawing it."""

    def show(self, symbol):
        log.info("display %s", symbol)

    def pump(self):
        pass

    def close(self):
        pass


class _SurfaceDisplay:
    def __init__(self):
        self._pygame = _pygame()
        self._pygame.font.init()
        self._surface = self._pygame.Surface(config.PITFT_SIZE)

    def show(self, symbol):
        log.info("display %s", symbol)
        render_symbol(self._surface, symbol)
        self._output()

    def pump(self):
        pass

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

    def _output(self):
        self._pygame.transform.scale(self._surface, self._window.get_size(), self._window)
        self._pygame.display.flip()

    def pump(self):
        # The window must handle events or the OS marks it as not responding.
        self._pygame.event.pump()


class FramebufferDisplay(_SurfaceDisplay):
    """Writes the image straight to the PiTFT framebuffer (fb0 on the Pi, RGB565)."""

    def __init__(self):
        super().__init__()
        self._data = None
        self._written_at = 0.0

    def _output(self):
        self._data = rgb565(self._pygame.image.tobytes(self._surface, "RGB"))
        self._write()

    def _write(self):
        with open(config.PITFT_FRAMEBUFFER, "r+b") as framebuffer:
            framebuffer.write(self._data)
        self._written_at = time.monotonic()

    def pump(self):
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
