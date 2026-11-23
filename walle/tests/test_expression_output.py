import subprocess

import pygame
import pytest

from walle import config
from walle.hw import audio, display
from walle.hw.audio import EspeakSpeaker, find_espeak, speech_commands
from walle.hw.display import BACKGROUND, SYMBOLS, render_symbol, rgb565
from walle.procs.expression import MOOD_SYMBOLS, STATE_SYMBOLS


@pytest.fixture(scope="module")
def surface():
    pygame.font.init()
    return pygame.Surface(config.PITFT_SIZE)


def drawn_pixels(surface):
    data = pygame.image.tobytes(surface, "RGB")
    background = bytes(BACKGROUND)
    return sum(data[index:index + 3] != background for index in range(0, len(data), 3 * 7))


def test_every_face_symbol_can_be_drawn():
    assert set(STATE_SYMBOLS.values()) | set(MOOD_SYMBOLS.values()) <= set(SYMBOLS)


@pytest.mark.parametrize("symbol", SYMBOLS)
def test_render_symbol_draws_something(surface, symbol):
    render_symbol(surface, symbol)
    assert drawn_pixels(surface) > 100


def test_symbols_look_different(surface):
    images = set()
    for symbol in SYMBOLS:
        render_symbol(surface, symbol)
        images.add(pygame.image.tobytes(surface, "RGB"))
    assert len(images) == len(SYMBOLS)


def test_render_symbol_rejects_unknown_symbol(surface):
    with pytest.raises(ValueError):
        render_symbol(surface, "heart")


def test_rgb565_packs_colors_little_endian():
    pixels = bytes([255, 255, 255, 255, 0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0])
    assert rgb565(pixels) == bytes([0xFF, 0xFF, 0x00, 0xF8, 0xE0, 0x07, 0x1F, 0x00, 0x00, 0x00])


def test_framebuffer_display_writes_rgb565_and_redraws(tmp_path, monkeypatch):
    width, height = config.PITFT_SIZE
    framebuffer = tmp_path / "fb0"
    framebuffer.write_bytes(bytes(width * height * 2))
    monkeypatch.setattr(config, "PITFT_FRAMEBUFFER", str(framebuffer))
    clock = {"now": 100.0}
    monkeypatch.setattr(display.time, "monotonic", lambda: clock["now"])

    screen = display.FramebufferDisplay()
    screen.show("smile")
    image = framebuffer.read_bytes()
    assert len(image) == width * height * 2
    assert image[:2] == bytes([0x61, 0x08])  # BACKGROUND (15, 15, 15) is 0x0861 in RGB565

    framebuffer.write_bytes(bytes(width * height * 2))  # the console draws over it
    clock["now"] += config.PITFT_REDRAW_SECONDS / 2
    screen.pump()
    assert framebuffer.read_bytes() != image
    clock["now"] += config.PITFT_REDRAW_SECONDS
    screen.pump()
    assert framebuffer.read_bytes() == image


def test_speech_commands_send_text_through_stdin():
    assert speech_commands("espeak-ng") == [["espeak-ng", *config.ESPEAK_ARGS]]
    assert speech_commands("espeak-ng", "plughw:2,0") == [
        ["espeak-ng", *config.ESPEAK_ARGS, "--stdout"],
        ["aplay", "-q", "-D", "plughw:2,0"],
    ]


class FakeStream:
    def __init__(self):
        self.written = b""
        self.closed = False

    def write(self, data):
        self.written += data

    def close(self):
        self.closed = True


class FakeProcess:
    def __init__(self, command, stdin=None, stdout=None, stderr=None):
        self.command = command
        self.stdin = FakeStream() if stdin == subprocess.PIPE else stdin
        self.stdout = FakeStream() if stdout == subprocess.PIPE else stdout
        self.running = True

    def poll(self):
        return None if self.running else 0

    def terminate(self):
        self.running = False


class FakePopen:
    def __init__(self):
        self.started = []

    def __call__(self, command, **kwargs):
        process = FakeProcess(command, **kwargs)
        self.started.append(process)
        return process


def test_espeak_speaker_writes_text_to_stdin():
    popen = FakePopen()
    EspeakSpeaker(espeak="espeak-ng", popen=popen).say("Hi! -v xx")
    (process,) = popen.started
    assert process.command == ["espeak-ng", *config.ESPEAK_ARGS]
    assert process.stdin.written == b"Hi! -v xx"
    assert process.stdin.closed


def test_espeak_speaker_pipes_to_aplay_for_a_device():
    popen = FakePopen()
    EspeakSpeaker(espeak="espeak-ng", device="plughw:2,0", popen=popen).say("Hi")
    espeak, player = popen.started
    assert player.command[0] == "aplay"
    assert player.stdin is espeak.stdout
    assert espeak.stdout.closed


def test_new_speech_cuts_off_the_previous_one():
    popen = FakePopen()
    speaker = EspeakSpeaker(espeak="espeak-ng", popen=popen)
    speaker.say("first")
    speaker.say("second")
    first, second = popen.started
    assert not first.running
    assert second.running
    speaker.close()
    assert not second.running


def test_find_espeak_explains_how_to_install(monkeypatch):
    monkeypatch.setattr(audio.shutil, "which", lambda command: None)
    monkeypatch.setattr(audio, "WINDOWS_ESPEAK", audio.Path("missing-espeak.exe"))
    with pytest.raises(FileNotFoundError, match="apt install espeak-ng"):
        find_espeak()


def test_find_espeak_uses_path(monkeypatch):
    monkeypatch.setattr(audio.shutil, "which", lambda command: f"/usr/bin/{command}")
    assert find_espeak() == "/usr/bin/espeak-ng"
