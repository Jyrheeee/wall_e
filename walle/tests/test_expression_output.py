import subprocess

import pygame
import pytest

from walle import config
from walle.animation import animation
from walle.hw import audio, display
from walle.hw.audio import EspeakSpeaker, find_espeak, speech_commands
from walle.hw.display import BACKGROUND, SYMBOLS, render_frame, render_symbol, rgb565
from walle.preview_faces import animations_to_show, save_strips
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


@pytest.mark.parametrize("symbol", SYMBOLS)
@pytest.mark.parametrize("talking", [False, True])
def test_animation_frames_change_from_one_to_the_next(surface, symbol, talking):
    images = []
    for frame, _ in animation(symbol, talking):
        render_frame(surface, frame)
        images.append(pygame.image.tobytes(surface, "RGB"))
    frames = [frame for frame, _ in animation(symbol, talking)]
    for index in range(len(frames)):
        following = (index + 1) % len(frames)
        if frames[index] != frames[following]:
            assert images[index] != images[following], (frames[index], frames[following])


@pytest.fixture
def framebuffer(tmp_path, monkeypatch):
    width, height = config.PITFT_SIZE
    path = tmp_path / "fb0"
    path.write_bytes(bytes(width * height * 2))
    monkeypatch.setattr(config, "PITFT_FRAMEBUFFER", str(path))
    clock = {"now": 100.0}
    monkeypatch.setattr(display.time, "monotonic", lambda: clock["now"])
    return path, clock


def test_framebuffer_display_plays_the_animation(framebuffer):
    path, clock = framebuffer
    screen = display.FramebufferDisplay()
    steps = animation("sound_waves")
    screen.show("sound_waves")
    first = path.read_bytes()

    clock["now"] += steps[0][1] / 2
    screen.pump()
    assert path.read_bytes() == first  # not due yet
    clock["now"] += steps[0][1]
    screen.pump()
    second = path.read_bytes()
    assert second != first
    clock["now"] += sum(seconds for _, seconds in steps)  # one full loop later: same frame again
    screen.pump()
    assert path.read_bytes() == second


def test_framebuffer_display_shows_the_talking_mouth(framebuffer):
    path, clock = framebuffer
    screen = display.FramebufferDisplay()
    screen.show("smile")
    resting = path.read_bytes()
    screen.show("smile", talking=True)
    assert path.read_bytes() == resting  # the talking loop starts with the mouth closed
    clock["now"] += animation("smile", talking=True)[0][1] * 1.2
    screen.pump()
    assert path.read_bytes() != resting
    screen.show("stars", talking=True)  # no mouth: plays the normal stars animation


def test_upside_down_pitft_gets_the_frame_turned_180_degrees(framebuffer, monkeypatch):
    import numpy

    path, _ = framebuffer
    images = {}
    for upside_down in (False, True):
        monkeypatch.setattr(config, "PITFT_UPSIDE_DOWN", upside_down)
        display.FramebufferDisplay().show("smile")
        images[upside_down] = numpy.frombuffer(path.read_bytes(), dtype="<u2")
    assert (images[True] == images[False][::-1]).all()
    assert not (images[True] == images[False]).all()


def test_display_rejects_unknown_symbol(framebuffer):
    with pytest.raises(ValueError):
        display.FramebufferDisplay().show("heart")


def test_preview_saves_a_strip_per_animation(tmp_path):
    keys = animations_to_show(["smile", "stars"])
    assert keys == [("smile", False), ("smile", True), ("stars", False)]
    save_strips(keys, tmp_path)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["smile.png", "smile_talking.png", "stars.png"]


VOICE = ["espeak-ng", *config.ESPEAK_ARGS, "-a", str(config.ESPEAK_AMPLITUDE)]


def test_speech_commands_send_text_through_stdin():
    assert speech_commands("espeak-ng") == [VOICE]
    assert speech_commands("espeak-ng", "plughw:2,0") == [
        [*VOICE, "--stdout"],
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
    assert process.command == VOICE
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
    assert not speaker.speaking()
    speaker.say("first")
    speaker.say("second")
    first, second = popen.started
    assert not first.running
    assert second.running
    assert speaker.speaking()
    speaker.close()
    assert not second.running
    assert not speaker.speaking()


def test_espeak_speaker_stops_speaking_when_playback_ends():
    popen = FakePopen()
    speaker = EspeakSpeaker(espeak="espeak-ng", device="plughw:2,0", popen=popen)
    speaker.say("Hi")
    espeak, player = popen.started
    espeak.running = False  # espeak finished writing, aplay still playing
    assert speaker.speaking()
    player.running = False
    assert not speaker.speaking()


def test_find_espeak_explains_how_to_install(monkeypatch):
    monkeypatch.setattr(audio.shutil, "which", lambda command: None)
    monkeypatch.setattr(audio, "WINDOWS_ESPEAK", audio.Path("missing-espeak.exe"))
    with pytest.raises(FileNotFoundError, match="apt install espeak-ng"):
        find_espeak()


def test_find_espeak_uses_path(monkeypatch):
    monkeypatch.setattr(audio.shutil, "which", lambda command: f"/usr/bin/{command}")
    assert find_espeak() == "/usr/bin/espeak-ng"


def test_thinking_face_draws_more_dots_as_it_fills(surface):
    from walle.animation import Frame
    import pygame

    def lit_pixels(dots):
        render_frame(surface, Frame("thinking_face", phase=dots / 4))
        pixels = pygame.surfarray.array3d(surface)
        return int((pixels != BACKGROUND).any(axis=2).sum())

    counts = [lit_pixels(dots) for dots in range(4)]
    assert counts == sorted(counts) and len(set(counts)) == 4
