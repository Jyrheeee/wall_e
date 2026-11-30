"""Preview the animated PiTFT symbols.

    python -m walle.preview_faces                  # play each animation (laptop window, or the PiTFT on the Pi)
    python -m walle.preview_faces smile stars      # only these symbols
    python -m walle.preview_faces --seconds 6 --loop
    python -m walle.preview_faces --save DIR       # save each animation as a PNG strip of its frames

The window or framebuffer follows WALLE_DISPLAY, like walle.main. Ctrl+C stops.
"""

import argparse
import os
import sys
import time
from pathlib import Path

from walle import config
from walle.animation import TALKING_SYMBOLS, animation
from walle.hw import display


def animations_to_show(symbols):
    """(symbol, talking) for each requested symbol: its idle animation, then talking if it has one."""
    keys = []
    for symbol in symbols:
        keys.append((symbol, False))
        if symbol in TALKING_SYMBOLS:
            keys.append((symbol, True))
    return keys


def save_strips(keys, folder):
    """Write one PNG per animation: its frames side by side at half size, with their times."""
    pygame = display._pygame()
    pygame.font.init()
    font = pygame.font.Font(None, 20)
    width, height = config.PITFT_SIZE
    cell = (width // 2, height // 2)
    surface = pygame.Surface(config.PITFT_SIZE)
    folder.mkdir(parents=True, exist_ok=True)
    for symbol, talking in keys:
        steps = animation(symbol, talking)
        strip = pygame.Surface((cell[0] * len(steps), cell[1] + 20))
        strip.fill((40, 40, 40))
        for index, (frame, seconds) in enumerate(steps):
            display.render_frame(surface, frame)
            strip.blit(pygame.transform.smoothscale(surface, cell), (index * cell[0], 0))
            label = font.render(f"{seconds:.2f}s", True, (220, 220, 220))
            strip.blit(label, (index * cell[0] + 4, cell[1] + 2))
        path = folder / f"{symbol}{'_talking' if talking else ''}.png"
        pygame.image.save(strip, str(path))
        print(f"saved {path} ({len(steps)} frames)")


def play(keys, seconds, loop):
    screen = display.open_display()
    try:
        while True:
            for symbol, talking in keys:
                print(f"{symbol}{' (talking)' if talking else ''}", flush=True)
                screen.show(symbol, talking)
                deadline = time.monotonic() + seconds
                while time.monotonic() < deadline:
                    screen.pump()
                    time.sleep(0.01)
            if not loop:
                return
    finally:
        screen.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("symbols", nargs="*", metavar="symbol", help=f"any of: {', '.join(display.SYMBOLS)}")
    parser.add_argument("--seconds", type=float, default=4.0, help="how long to play each animation")
    parser.add_argument("--loop", action="store_true", help="repeat until Ctrl+C")
    parser.add_argument("--save", type=Path, metavar="DIR", help="save PNG strips instead of playing")
    args = parser.parse_args(argv)
    unknown = [symbol for symbol in args.symbols if symbol not in display.SYMBOLS]
    if unknown:
        parser.error(f"unknown symbols: {', '.join(unknown)}")
    keys = animations_to_show(args.symbols or display.SYMBOLS)
    if args.save:
        save_strips(keys, args.save)
        return 0
    try:
        play(keys, args.seconds, args.loop)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    sys.exit(main())
