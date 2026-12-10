"""Answer user text using the rules first and the LLM for what the rules can't handle.

Text is handled in this order:
    1. Commands and plain arithmetic: rules, without the LLM (rules.quick_reply).
    2. Word problems: the LLM writes only the math expression, and Python computes it.
    3. Everything else: the LLM writes only the speech and the mood, so it can't move the wheels.
"""

import json
import time
from pathlib import Path

import requests

from walle import config
from walle.llm.rules import (
    UNKNOWN_SAY,
    fallback_reply,
    looks_like_math,
    make_reply,
    math_reply,
    quick_reply,
)

LLM_DIR = Path(__file__).parent

MAX_SAY_WORDS = 10
MOODS = frozenset({"happy", "curious", "sad", "excited", "neutral"})


def build_prompt(system_prompt, turns, text):
    """Build a ChatML prompt from earlier (user, assistant) turns.

    Unchanging text comes first so the server can cache it.
    """
    parts = [f"<|im_start|>system\n{system_prompt}<|im_end|>\n"]
    for user_text, assistant_text in turns:
        parts.append(f"<|im_start|>user\n{user_text}<|im_end|>\n")
        parts.append(f"<|im_start|>assistant\n{assistant_text}<|im_end|>\n")
    parts.append(f"<|im_start|>user\n{text}<|im_end|>\n")
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def shorten_say(text, max_words=MAX_SAY_WORDS):
    """Limit speech to max_words, ending at a sentence or comma so it isn't cut mid-thought."""
    words = text.split()
    if len(words) <= max_words:
        return " ".join(words)
    kept = words[:max_words]
    for end in range(len(kept) - 1, -1, -1):
        if kept[end][-1] in ".!?":
            return " ".join(kept[:end + 1])
    # A comma cut keeps at least two words, so it never leaves just "Well."
    for end in range(len(kept) - 1, 0, -1):
        if kept[end][-1] == ",":
            return " ".join(kept[:end + 1]).rstrip(",") + "."
    return " ".join(kept)


def parse_chat_output(raw_output):
    """Return (reply, model turn to remember), or None if the output can't be used."""
    try:
        data = json.loads(raw_output)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("say"), str):
        return None
    say = shorten_say(data["say"])
    if not say:
        return None

    mood = data.get("mood")
    mood = mood if isinstance(mood, str) and mood in MOODS else "neutral"
    actions = []
    if say.lower().startswith("i don't know"):
        say = UNKNOWN_SAY
        actions = [{"type": "shake_head"}]
    return make_reply(say=say, actions=actions, mood=mood), json.dumps({"say": say, "mood": mood})


def _load_prompt(name):
    """Load a task's system prompt and examples, and its output grammar."""
    data = json.loads((LLM_DIR / f"{name}_prompt.json").read_text(encoding="utf-8"))
    examples = [
        (example["user"], example["reply"] if isinstance(example["reply"], str) else json.dumps(example["reply"]))
        for example in data["examples"]
    ]
    grammar = (LLM_DIR / f"{name}.gbnf").read_text(encoding="utf-8")
    return data["system"], examples, grammar


class WalleBrain:
    """Answers user text, keeping the last few chat turns as history."""

    def __init__(self, url=config.LLM_URL, timeout=config.LLM_TIMEOUT_S):
        self._url = url
        self._timeout = timeout
        self._chat_system, self._chat_examples, self._chat_grammar = _load_prompt("chat")
        self._math_system, self._math_examples, self._math_grammar = _load_prompt("math")
        self._history = []

    def clear_history(self):
        self._history.clear()

    def warm_up(self, wait_seconds=120, sleep=time.sleep, clock=time.monotonic):
        """Wait for llama-server, then load the chat prompt into its cache so the first chat is fast.

        On the Pi, the first prompt takes many seconds to process, and llama-server may still be
        loading the model when the robot starts. Returns True once the prompt is cached.
        """
        deadline = clock() + wait_seconds
        while True:
            try:
                requests.get(f"{self._url}/health", timeout=2).raise_for_status()
                break
            except requests.RequestException:
                if clock() >= deadline:
                    return False
                sleep(2)
        prompt = build_prompt(self._chat_system, self._chat_examples, "Hi!")
        return self._complete(prompt, self._chat_grammar, 1) is not None

    def ask(self, text):
        """Return a reply for the text. This always returns a valid reply."""
        reply = quick_reply(text)
        if reply is not None:
            return reply
        if looks_like_math(text):
            return self._ask_math(text)
        return self._ask_chat(text)

    def _ask_math(self, text):
        prompt = build_prompt(self._math_system, self._math_examples, text)
        expression = self._complete(prompt, self._math_grammar, config.LLM_MATH_MAX_TOKENS)
        reply = math_reply(expression.strip()) if expression else None
        return reply or fallback_reply()

    def _ask_chat(self, text):
        prompt = build_prompt(self._chat_system, self._chat_examples + self._history, text)
        parsed = parse_chat_output(self._complete(prompt, self._chat_grammar, config.LLM_CHAT_MAX_TOKENS))
        if parsed is None:
            return fallback_reply()
        reply, model_turn = parsed
        if config.LLM_HISTORY_TURNS > 0:  # (history[:-0] would keep everything)
            self._history.append((text, model_turn))
            del self._history[:-config.LLM_HISTORY_TURNS]
        return reply

    def _complete(self, prompt, grammar, max_tokens):
        """Return the raw model output, or None if the server call fails."""
        payload = {
            "prompt": prompt,
            "grammar": grammar,
            "cache_prompt": True,
            "temperature": config.LLM_TEMPERATURE,
            "n_predict": max_tokens,
        }
        try:
            response = requests.post(f"{self._url}/completion", json=payload, timeout=self._timeout)
            response.raise_for_status()
            return response.json()["content"]
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return None
