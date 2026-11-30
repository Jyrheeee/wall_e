"""USB speaker (used by expression) and USB microphone (used by brain)."""

import logging
import shutil
import subprocess
import sys
import threading
import wave
from pathlib import Path

from walle import config

log = logging.getLogger(__name__)

WINDOWS_ESPEAK = Path(r"C:\Program Files\eSpeak NG\espeak-ng.exe")


def find_espeak(command=None):
    """Return the espeak-ng executable path, or raise with an install hint."""
    command = command or config.ESPEAK_COMMAND
    found = shutil.which(command)
    if found:
        return found
    if sys.platform == "win32" and WINDOWS_ESPEAK.exists():
        return str(WINDOWS_ESPEAK)
    raise FileNotFoundError(
        f"{command} not found. Install it (Pi: sudo apt install espeak-ng; "
        "Windows: winget install eSpeak-NG.eSpeak-NG) or set WALLE_SPEECH=log."
    )


def speech_commands(espeak, device=None):
    """Commands that speak text read from stdin. Text goes through stdin, never as an argument."""
    voice = [espeak, *config.ESPEAK_ARGS, "-a", str(config.ESPEAK_AMPLITUDE)]
    if device is None:
        return [voice]
    return [[*voice, "--stdout"], ["aplay", "-q", "-D", device]]


class LogSpeaker:
    """Logs speech instead of playing it."""

    def say(self, text):
        log.info("say %r", text)

    def speaking(self):
        return False

    def close(self):
        pass


class EspeakSpeaker:
    """Speaks with espeak-ng without blocking. New speech cuts off the previous one."""

    def __init__(self, espeak=None, device=None, popen=subprocess.Popen):
        self._commands = speech_commands(espeak or find_espeak(), device)
        self._popen = popen
        self._processes = []

    def say(self, text):
        log.info("say %r", text)
        self.stop()
        first_command, *rest = self._commands
        first = self._popen(
            first_command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE if rest else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._processes = [first]
        if rest:
            player = self._popen(rest[0], stdin=first.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            first.stdout.close()
            self._processes.append(player)
        first.stdin.write(text.encode("utf-8"))
        first.stdin.close()

    def speaking(self):
        """True while the speech is still playing (the face moves its mouth then)."""
        return any(process.poll() is None for process in self._processes)

    def stop(self):
        for process in self._processes:
            if process.poll() is None:
                process.terminate()
        self._processes = []

    def close(self):
        self.stop()


def open_speaker():
    if config.SPEECH == "log":
        return LogSpeaker()
    if config.SPEECH == "espeak":
        return EspeakSpeaker(device=config.SPEAKER_DEVICE)
    raise ValueError(f'WALLE_SPEECH must be "espeak" or "log", not {config.SPEECH!r}')


# Every microphone records 16 kHz mono 16-bit audio: start() begins, stop() returns the bytes.


class ArecordMicrophone:
    """Records with ALSA's arecord (on the Pi)."""

    CHUNK_BYTES = 3200  # 0.1 s

    def __init__(self, device, popen=subprocess.Popen):
        self._command = [
            "arecord", "-q", "-D", device, "-f", "S16_LE",
            "-r", str(config.SAMPLE_RATE), "-c", "1", "-t", "raw",
        ]
        self._popen = popen
        self._process = None
        self._reader = None
        self._chunks = []

    def start(self):
        self._chunks = []
        self._process = self._popen(self._command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        # Read continuously; otherwise the pipe fills up after about 2 seconds and arecord stalls.
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        while True:
            chunk = self._process.stdout.read(self.CHUNK_BYTES)
            if not chunk:
                return
            self._chunks.append(chunk)

    def stop(self):
        self._process.terminate()
        try:
            self._process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            # A stalled USB mic can leave arecord ignoring SIGTERM; don't let that crash the brain.
            self._process.kill()
            self._process.wait()
        self._reader.join(timeout=2)
        return b"".join(self._chunks)


class SoundDeviceMicrophone:
    """Records with the sounddevice package (on the laptop)."""

    def __init__(self):
        import sounddevice

        self._sounddevice = sounddevice
        self._stream = None
        self._chunks = []

    def start(self):
        self._chunks = []
        self._stream = self._sounddevice.RawInputStream(
            samplerate=config.SAMPLE_RATE, channels=1, dtype="int16", callback=self._collect
        )
        self._stream.start()

    def _collect(self, data, frames, time_info, status):
        self._chunks.append(bytes(data))

    def stop(self):
        self._stream.stop()
        self._stream.close()
        return b"".join(self._chunks)


class FileMicrophone:
    """Returns the same 16 kHz mono WAV every time, to test voice input without speaking."""

    def __init__(self, path):
        with wave.open(str(path)) as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (config.SAMPLE_RATE, 1, 2):
                raise ValueError(f"{path} must be a 16 kHz mono 16-bit WAV")
            self._audio = source.readframes(source.getnframes())

    def start(self):
        pass

    def stop(self):
        return self._audio


def open_microphone():
    """Return a microphone, or None when voice input is off."""
    if config.MIC_BACKEND == "none":
        return None
    if config.MIC_BACKEND == "arecord":
        return ArecordMicrophone(config.MIC_DEVICE)
    if config.MIC_BACKEND == "sounddevice":
        return SoundDeviceMicrophone()
    if config.MIC_BACKEND == "file":
        return FileMicrophone(config.MIC_FILE)
    raise ValueError(f'WALLE_MIC_BACKEND must be "arecord", "sounddevice", "file", or "none", not {config.MIC_BACKEND!r}')
