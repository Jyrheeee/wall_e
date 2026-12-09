"""Score voice input: speak each test command with espeak-ng, transcribe it with whisper, then answer.

espeak-ng's robotic voice is harder to understand than a person, so treat the result as a
rough lower bound. A real check needs recordings of people speaking.

Usage:
    python -m walle.tests.eval_voice [--commands FILE] [--prompt TEXT]
Needs llama-server running for chat and word problems.
"""

import argparse
import json
import re
import statistics
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy
import requests

from walle import config
from walle.hw.audio import find_espeak
from walle.llm.rules import fallback_reply
from walle.llm.walle_brain import WalleBrain
from walle.stt import WhisperTranscriber
from walle.tests.eval_llm import COMMANDS_PATH, score, summarize


def synthesize(text, espeak):
    """Speak text with espeak-ng and return 16 kHz mono 16-bit audio."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "speech.wav"
        subprocess.run([espeak, *config.EVAL_ESPEAK_ARGS, "-w", str(path)], input=text.encode("utf-8"), check=True)
        with wave.open(str(path)) as source:
            rate = source.getframerate()
            samples = numpy.frombuffer(source.readframes(source.getnframes()), dtype=numpy.int16)
    times = numpy.arange(0, len(samples) / rate, 1 / config.SAMPLE_RATE)
    return numpy.interp(times, numpy.arange(len(samples)) / rate, samples).astype(numpy.int16).tobytes()


def same_words(heard, text):
    def words(value):
        return re.findall(r"[a-z0-9']+", (value or "").lower())

    return words(heard) == words(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commands", type=Path, default=COMMANDS_PATH)
    parser.add_argument("--prompt", default=config.WHISPER_PROMPT, help="words whisper should expect")
    args = parser.parse_args()

    try:
        requests.get(f"{config.LLM_URL}/health", timeout=5).raise_for_status()
    except requests.RequestException as error:
        sys.exit(f"llama-server isn't ready at {config.LLM_URL}: {error}")

    espeak = find_espeak()
    transcriber = WhisperTranscriber(prompt=args.prompt)
    brain = WalleBrain()
    results = []
    for case in json.loads(args.commands.read_text(encoding="utf-8")):
        brain.clear_history()
        audio = synthesize(case["text"], espeak)
        start = time.perf_counter()
        heard = transcriber.transcribe(audio)
        seconds = time.perf_counter() - start
        reply = brain.ask(heard) if heard else fallback_reply()
        results.append(
            {
                "category": case["category"],
                "text": case["text"],
                "heard": heard,
                "reply": reply,
                "failure": score(case, reply),
                "seconds": seconds,
            }
        )

    summary = summarize(results)
    correct = sum(counts[0] for counts in summary.values())
    exact = sum(same_words(result["heard"], result["text"]) for result in results)
    print(f"prompt: {args.prompt!r}")
    print("  ".join(f"{name}={c}/{t}" for name, (c, t) in summary.items()))
    print(f"total {correct}/{len(results)} ({correct / len(results):.0%}); "
          f"exact transcripts {exact}/{len(results)}; "
          f"whisper median {statistics.median(r['seconds'] for r in results):.2f}s")
    for result in results:
        if result["failure"] or not same_words(result["heard"], result["text"]):
            status = result["failure"] or "ok"
            print(f"  [{status}] {result['text']!r} -> heard {result['heard']!r}")


if __name__ == "__main__":
    main()
