import io
import subprocess
import threading
import wave

import numpy
import pytest

from walle import config, stt
from walle.hw.audio import ArecordMicrophone, FileMicrophone
from walle.hw.buttons import KeyboardButton
from walle.procs.brain import CONFUSED_MOOD, NOT_HEARD_SAY, PressDetector, handle_voice, record_while_pressed, transcribe_speech
from walle.stt import WhisperTranscriber, audio_rms, clean_transcript, is_speech, speech_rms


def tone(seconds, amplitude=3000, frequency=440):
    samples = numpy.arange(int(seconds * config.SAMPLE_RATE))
    return (amplitude * numpy.sin(2 * numpy.pi * frequency * samples / config.SAMPLE_RATE)).astype(numpy.int16).tobytes()


def silence(seconds):
    return bytes(int(seconds * config.SAMPLE_RATE) * 2)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("\n Turn left and dance.\n", "Turn left and dance."),
        (" [BLANK_AUDIO]\n", None),
        ("(wind blowing) Go forward.", "Go forward."),
        ("*music*", None),
        (" - Stop!", "Stop!"),
        ("", None),
        ("...", None),
        (" What is\n 12 times 7?", "What is 12 times 7?"),
    ],
)
def test_clean_transcript(raw, expected):
    assert clean_transcript(raw) == expected


def test_audio_rms():
    assert audio_rms(b"") == 0.0
    assert audio_rms(silence(0.5)) == 0.0
    assert audio_rms(tone(0.5, 3000)) == pytest.approx(3000 / 2**0.5, rel=0.01)
    assert audio_rms(tone(0.5) + b"\x01") > 0  # an odd byte at the end is ignored


@pytest.mark.parametrize(
    "audio, expected",
    [(tone(1.0), True), (tone(0.1), False), (silence(1.0), False), (tone(1.0, amplitude=50), False)],
)
def test_is_speech_skips_short_or_quiet_clips(audio, expected):
    assert is_speech(audio) is expected


def test_low_rumble_is_not_speech():
    # The robot's mic hears a loud rumble around 20-35 Hz even in a quiet room.
    rumble = tone(1.0, amplitude=3000, frequency=25)
    assert audio_rms(rumble) > config.SILENCE_RMS
    assert speech_rms(rumble) < 0.05 * audio_rms(rumble)
    assert not is_speech(rumble)


def test_speech_rms_keeps_the_voice_band():
    voice = numpy.frombuffer(tone(1.0), dtype=numpy.int16).astype(int)
    rumble = numpy.frombuffer(tone(1.0, amplitude=3000, frequency=25), dtype=numpy.int16).astype(int)
    mixed = numpy.clip(voice + rumble, -32768, 32767).astype(numpy.int16).tobytes()
    assert speech_rms(mixed) == pytest.approx(audio_rms(tone(1.0)), rel=0.05)
    assert speech_rms(b"") == 0.0


class FakeRun:
    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.returncode = returncode
        self.commands = []
        self.wav = None

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        with wave.open(command[command.index("-f") + 1]) as source:
            self.wav = (source.getframerate(), source.getnchannels(), source.readframes(source.getnframes()))
        return subprocess.CompletedProcess(command, self.returncode, self.stdout, "error text")


def test_transcriber_writes_16khz_wav_and_cleans_output():
    run = FakeRun(stdout="\n Turn left. [BLANK_AUDIO]\n")
    audio = tone(1.0)
    transcriber = WhisperTranscriber(cli="whisper-cli", model="tiny.bin", prompt=None, run=run)
    assert transcriber.transcribe(audio) == "Turn left."
    assert run.wav == (16000, 1, audio)
    command = run.commands[0]
    assert command[:3] == ["whisper-cli", "-m", "tiny.bin"]
    assert {"-nt", "-np"} <= set(command)
    assert command[command.index("-l") + 1] == "en"
    assert "--prompt" not in command


def test_transcriber_passes_prompt():
    run = FakeRun(stdout="Stop.")
    WhisperTranscriber(cli="w", model="m", prompt="robot commands", run=run).transcribe(tone(1.0))
    command = run.commands[0]
    assert command[command.index("--prompt") + 1] == "robot commands"


def test_transcriber_returns_none_when_whisper_fails():
    run = FakeRun(stdout="garbage", returncode=1)
    assert WhisperTranscriber(cli="w", model="m", prompt=None, run=run).transcribe(tone(1.0)) is None


def test_find_whisper_explains_where_it_looked(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WHISPER_CLI", None)
    monkeypatch.setattr(stt, "WHISPER_CLI_PLACES", [tmp_path / "missing-cli"])
    monkeypatch.setattr(stt.shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError, match="missing-cli"):
        stt.find_whisper_cli()


def test_find_whisper_uses_configured_path(monkeypatch, tmp_path):
    model = tmp_path / "ggml-tiny.en.bin"
    model.write_bytes(b"model")
    monkeypatch.setattr(config, "WHISPER_MODEL", str(model))
    assert stt.find_whisper_model() == str(model)
    monkeypatch.setattr(config, "WHISPER_MODEL", str(tmp_path / "nope.bin"))
    with pytest.raises(FileNotFoundError):
        stt.find_whisper_model()


class FakeArecord:
    def __init__(self, command, stdout=None, stderr=None):
        self.command = command
        self.stdout = io.BytesIO(tone(0.5))
        self.terminated = False

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0


def test_arecord_microphone_reads_raw_16khz_audio():
    started = []

    def popen(command, **kwargs):
        started.append(FakeArecord(command, **kwargs))
        return started[-1]

    microphone = ArecordMicrophone("plughw:CARD=Device,DEV=0", popen=popen)
    microphone.start()
    audio = microphone.stop()
    process = started[0]
    assert audio == tone(0.5)
    assert process.terminated
    assert process.command[process.command.index("-D") + 1] == "plughw:CARD=Device,DEV=0"
    assert process.command[process.command.index("-r") + 1] == "16000"
    assert process.command[process.command.index("-t") + 1] == "raw"


def test_file_microphone_replays_a_16khz_wav(tmp_path):
    path = tmp_path / "speech.wav"
    stt.write_wav(path, tone(0.5))
    microphone = FileMicrophone(path)
    microphone.start()
    assert microphone.stop() == tone(0.5)


def test_file_microphone_rejects_other_formats(tmp_path):
    path = tmp_path / "speech.wav"
    with wave.open(str(path), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(22050)
        target.writeframes(tone(0.1))
    with pytest.raises(ValueError):
        FileMicrophone(path)


class FakeMicrophone:
    def __init__(self, audio):
        self.audio = audio
        self.recording = False

    def start(self):
        self.recording = True

    def stop(self):
        self.recording = False
        return self.audio


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += seconds

    def __call__(self):
        return self.now


def test_record_stops_when_the_button_is_released():
    talk = threading.Event()
    talk.set()
    clock = FakeClock()
    releases = iter(range(10))

    def sleep(seconds):
        clock.sleep(seconds)
        if next(releases) == 4:
            talk.clear()

    microphone = FakeMicrophone(tone(0.3))
    audio = record_while_pressed(KeyboardButton(talk), microphone, lambda: False, max_seconds=8, sleep=sleep, clock=clock)
    assert audio == tone(0.3)
    assert not microphone.recording
    assert clock.now == pytest.approx(5 * config.TICK_SECONDS)


def test_record_stops_at_the_time_limit_and_releases_the_button():
    talk = threading.Event()
    talk.set()
    clock = FakeClock()
    microphone = FakeMicrophone(tone(0.3))
    record_while_pressed(KeyboardButton(talk), microphone, lambda: False, max_seconds=1, sleep=clock.sleep, clock=clock)
    assert clock.now == pytest.approx(1, abs=config.TICK_SECONDS)
    assert not talk.is_set()


class BrokenMicrophone:
    def start(self):
        raise OSError("no input device")

    def stop(self):
        raise AssertionError("stop() shouldn't run when start() failed")


def test_record_still_releases_the_button_when_the_mic_fails():
    talk = threading.Event()
    talk.set()
    with pytest.raises(OSError):
        record_while_pressed(KeyboardButton(talk), BrokenMicrophone(), lambda: False)
    assert not talk.is_set()


def test_voice_turn_survives_a_broken_microphone():
    talk = threading.Event()
    expressions = []
    voice = (KeyboardButton(talk), BrokenMicrophone(), FakeTranscriber("Stop."))
    reply = handle_voice(voice, FakeBrain(), expressions.append, print, print, threading.Event(), lambda: False)
    assert reply is None
    assert expressions[-2:] == [{"say": NOT_HEARD_SAY, "mood": CONFUSED_MOOD}, {"state": "idle"}]


class StuckArecord(FakeArecord):
    """Ignores SIGTERM, so it only stops when killed."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.killed = False

    def wait(self, timeout=None):
        if not self.killed and timeout is not None:
            raise subprocess.TimeoutExpired("arecord", timeout)
        return 0

    def kill(self):
        self.killed = True


def test_arecord_microphone_kills_a_stuck_arecord():
    started = []

    def popen(command, **kwargs):
        started.append(StuckArecord(command, **kwargs))
        return started[-1]

    microphone = ArecordMicrophone("plughw:CARD=Device,DEV=0", popen=popen)
    microphone.start()
    assert microphone.stop() == tone(0.5)
    assert started[0].killed


def test_press_detector_starts_one_recording_per_press():
    presses = PressDetector()
    # Held through a recording that hit the time limit: only the first reading starts one.
    readings = [False, True, True, True, False, True, False]
    assert [presses.new_press(pressed) for pressed in readings] == [False, True, False, False, False, True, False]


def test_record_stops_on_emergency_stop():
    talk = threading.Event()
    talk.set()
    clock = FakeClock()
    record_while_pressed(KeyboardButton(talk), FakeMicrophone(b""), lambda: True, sleep=clock.sleep, clock=clock)
    assert clock.now == 0


class FakeTranscriber:
    def __init__(self, text, thinking=None):
        self.text = text
        self.thinking = thinking
        self.calls = 0
        self.thinking_during_call = None

    def transcribe(self, audio):
        self.calls += 1
        if self.thinking is not None:
            self.thinking_during_call = self.thinking.is_set()
        return self.text


def test_transcribe_speech_skips_whisper_for_silence():
    transcriber, expressions = FakeTranscriber("Thank you."), []
    assert transcribe_speech(silence(1.0), transcriber, expressions.append, threading.Event()) is None
    assert transcriber.calls == 0
    assert expressions == [{"state": "transcribing"}]


def test_transcribe_speech_pauses_tracking_while_whisper_runs():
    thinking = threading.Event()
    transcriber = FakeTranscriber("Stop.", thinking)
    assert transcribe_speech(tone(1.0), transcriber, lambda m: None, thinking) == "Stop."
    assert transcriber.thinking_during_call is True
    assert not thinking.is_set()


class FakeBrain:
    def ask(self, text):
        return {"say": "", "actions": [{"type": "stop"}], "mood": "neutral", "calc": ""}


def voice_turn(audio, text):
    talk = threading.Event()
    talk.set()
    voice = (KeyboardButton(talk), FakeMicrophone(audio), FakeTranscriber(text))
    expressions, actions = [], []
    # The button is released at once, as if the user let go immediately.
    talk.clear()
    reply = handle_voice(voice, FakeBrain(), expressions.append, actions.append, actions.append,
                         threading.Event(), lambda: False)
    return reply, expressions, actions


def test_voice_turn_runs_the_heard_command():
    reply, expressions, actions = voice_turn(tone(1.0), "Stop.")
    assert reply["actions"] == [{"type": "stop"}]
    assert actions == [[{"type": "stop"}]]
    assert expressions[:2] == [{"state": "listening"}, {"state": "transcribing"}]
    assert expressions[-1] == {"state": "idle"}


@pytest.mark.parametrize("audio, text", [(silence(1.0), "Thank you."), (tone(1.0), None)])
def test_voice_turn_says_it_did_not_hear(audio, text):
    reply, expressions, actions = voice_turn(audio, text)
    assert reply is None
    assert actions == []
    assert expressions[-2:] == [{"say": NOT_HEARD_SAY, "mood": CONFUSED_MOOD}, {"state": "idle"}]
