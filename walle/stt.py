"""Speech to text with whisper.cpp (whisper-cli, model tiny.en).

whisper-cli runs once per utterance, so its memory is freed while the robot isn't listening.
"""

import logging
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy

from walle import config

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[1]
WHISPER_CLI_PLACES = [
    REPO_ROOT / "tools" / "whisper" / "Release" / "whisper-cli.exe",  # laptop download
    Path.home() / "whisper.cpp" / "build" / "bin" / "whisper-cli",  # Pi build
]
WHISPER_MODEL_PLACES = [
    REPO_ROOT / "models" / "ggml-tiny.en.bin",
    Path.home() / "models" / "ggml-tiny.en.bin",
    Path.home() / "whisper.cpp" / "models" / "ggml-tiny.en.bin",
]
# Whisper writes sounds it hears as "[BLANK_AUDIO]", "(wind blowing)", or "*music*".
_NON_SPEECH = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*")


def clean_transcript(text):
    """Remove non-speech tags and extra spaces. Returns None if no words are left."""
    text = " ".join(_NON_SPEECH.sub(" ", text).split()).strip(" -")
    return text if re.search(r"[A-Za-z0-9]", text) else None


def _samples(audio):
    return numpy.frombuffer(audio[: len(audio) // 2 * 2], dtype=numpy.int16)


def audio_rms(audio):
    """Loudness of 16-bit audio as root mean square."""
    samples = _samples(audio).astype(numpy.float64)
    return float(numpy.sqrt(numpy.mean(samples**2))) if len(samples) else 0.0


def speech_rms(audio):
    """Loudness of the speech band: RMS after removing everything below SPEECH_HIGHPASS_HZ.

    The robot's mic picks up a strong low rumble that made silence almost as loud as speech;
    speech itself is nearly all above 100 Hz. Only the silence check uses this; whisper gets the
    audio unchanged.
    """
    samples = _samples(audio).astype(numpy.float64)
    if not len(samples):
        return 0.0
    spectrum = numpy.fft.rfft(samples - samples.mean())
    spectrum[numpy.fft.rfftfreq(len(samples), 1 / config.SAMPLE_RATE) < config.SPEECH_HIGHPASS_HZ] = 0
    return float(numpy.sqrt(numpy.mean(numpy.fft.irfft(spectrum, len(samples)) ** 2)))


def audio_seconds(audio):
    return len(audio) / (2 * config.SAMPLE_RATE)


def is_speech(audio):
    """Skip clips that are too short or too quiet. Whisper invents words like "Thank you." for silence."""
    return audio_seconds(audio) >= config.MIN_SPEECH_SECONDS and speech_rms(audio) >= config.SILENCE_RMS


def write_wav(path, audio):
    with wave.open(str(path), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(config.SAMPLE_RATE)
        target.writeframes(audio)


def _find(configured, places, path_name, what):
    if configured:
        if Path(configured).exists():
            return str(configured)
        raise FileNotFoundError(f"{what} not found at {configured}")
    for place in places:
        if place.exists():
            return str(place)
    found = shutil.which(path_name) if path_name else None
    if found:
        return found
    raise FileNotFoundError(f"{what} not found. Looked in: {', '.join(str(place) for place in places)}")


def find_whisper_cli():
    return _find(config.WHISPER_CLI, WHISPER_CLI_PLACES, "whisper-cli", "whisper-cli")


def find_whisper_model():
    return _find(config.WHISPER_MODEL, WHISPER_MODEL_PLACES, None, "Whisper model ggml-tiny.en.bin")


class WhisperTranscriber:
    def __init__(self, cli=None, model=None, prompt=config.WHISPER_PROMPT, run=subprocess.run):
        self._cli = cli or find_whisper_cli()
        self._model = model or find_whisper_model()
        self._prompt = prompt
        self._run = run

    def transcribe(self, audio):
        """Return the words in 16 kHz mono audio, or None if nothing was understood."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "speech.wav"
            write_wav(path, audio)
            command = [
                self._cli, "-m", self._model, "-f", str(path),
                "-t", str(config.WHISPER_THREADS), "-l", "en", "-nt", "-np",
            ]
            if self._prompt:
                command += ["--prompt", self._prompt]
            try:
                result = self._run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            except subprocess.TimeoutExpired:
                log.error("whisper took over 60 s")
                return None
        if result.returncode != 0:
            log.error("whisper failed (exit %s): %s", result.returncode, result.stderr[-300:])
            return None
        return clean_transcript(result.stdout)
