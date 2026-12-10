import json

import pytest
import requests

from walle import config
from walle.llm import walle_brain
from walle.llm.rules import VALUE_RANGES, fallback_reply
from walle.llm.walle_brain import WalleBrain, build_prompt, parse_chat_output, shorten_say
from walle.tests.eval_llm import COMMANDS_PATH, TESTS_DIR, score, summarize

ACTION_TYPES = frozenset(VALUE_RANGES) | {
    "stop", "nod", "shake_head", "look_around", "wave", "arms_up", "point", "dance",
}
COMMAND_FILES = sorted(TESTS_DIR.glob("commands*.json"))


class FakeResponse:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self._body


class FakeServer:
    """Stands in for llama-server and records each request."""

    def __init__(self, monkeypatch, *contents):
        self.contents = list(contents)
        self.requests = []
        monkeypatch.setattr(walle_brain.requests, "post", self.post)

    def post(self, url, json, timeout):
        self.requests.append({"url": url, "json": json, "timeout": timeout})
        content = self.contents.pop(0)
        if isinstance(content, Exception):
            raise content
        return FakeResponse({"content": content})


def chat_output(say, mood="happy"):
    return json.dumps({"say": say, "mood": mood})


def test_build_prompt_layout():
    assert build_prompt("SYSTEM", [("Hi", "OUT")], "How are you?") == (
        "<|im_start|>system\nSYSTEM<|im_end|>\n"
        "<|im_start|>user\nHi<|im_end|>\n"
        "<|im_start|>assistant\nOUT<|im_end|>\n"
        "<|im_start|>user\nHow are you?<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


def test_chat_request_uses_chat_prompt_and_grammar(monkeypatch):
    server = FakeServer(monkeypatch, chat_output("Hi!"))
    reply = WalleBrain(url="http://robot:1", timeout=7).ask("Do you like music?")
    assert reply == {"say": "Hi!", "actions": [], "mood": "happy", "calc": ""}

    request = server.requests[0]
    assert request["url"] == "http://robot:1/completion"
    assert request["timeout"] == 7
    assert request["json"]["cache_prompt"] is True
    assert request["json"]["temperature"] == config.LLM_TEMPERATURE
    assert request["json"]["n_predict"] == config.LLM_CHAT_MAX_TOKENS
    assert "mood" in request["json"]["grammar"]
    assert "You are WALL-E" in request["json"]["prompt"]


def test_word_problem_uses_math_prompt_and_python_computes(monkeypatch):
    server = FakeServer(monkeypatch, "3+2")
    reply = WalleBrain().ask("I have 3 apples and buy 2 more. How many apples?")
    assert reply == {"say": "5", "actions": [{"type": "nod"}], "mood": "happy", "calc": "3+2"}

    request = server.requests[0]
    assert request["json"]["n_predict"] == config.LLM_MATH_MAX_TOKENS
    assert "arithmetic expression" in request["json"]["prompt"]
    assert "mood" not in request["json"]["grammar"]


@pytest.mark.parametrize("expression", ["3+", "3/0", "(", ""])
def test_word_problem_falls_back_on_invalid_expression(monkeypatch, expression):
    FakeServer(monkeypatch, expression)
    assert WalleBrain().ask("I have 3 apples and buy 2 more. How many?") == fallback_reply()


def test_commands_and_plain_math_do_not_call_the_server(monkeypatch):
    server = FakeServer(monkeypatch)
    brain = WalleBrain()
    assert brain.ask("turn left and dance")["actions"] == [{"type": "turn_left", "value": 90}, {"type": "dance"}]
    assert brain.ask("what is 12 times 7")["say"] == "84"
    assert server.requests == []


@pytest.mark.parametrize(
    "content",
    [
        requests.Timeout(),
        requests.ConnectionError(),
        '{"say": "Hel',
        '{"say": "   ", "mood": "happy"}',
    ],
)
def test_chat_falls_back_when_the_server_fails(monkeypatch, content):
    FakeServer(monkeypatch, content)
    assert WalleBrain().ask("Do you like music?") == fallback_reply()


@pytest.mark.parametrize(
    "text",
    ["Do you like music?", "I have 3 apples and buy 2 more. How many?"],
)
def test_ask_falls_back_on_unexpected_server_body(monkeypatch, text):
    monkeypatch.setattr(walle_brain.requests, "post", lambda *a, **k: FakeResponse(["oops"]))
    assert WalleBrain().ask(text) == fallback_reply()


@pytest.mark.parametrize(
    "raw",
    ["", "not json", "[]", "null", None, '{"mood": "happy"}', '{"say": 5, "mood": "happy"}', '{"say": ""}'],
)
def test_parse_chat_output_refuses_unusable_output(raw):
    assert parse_chat_output(raw) is None


@pytest.mark.parametrize("mood", ["angry", "", 5, None, ["happy"]])
def test_parse_chat_output_replaces_invalid_mood(mood):
    reply, _ = parse_chat_output(json.dumps({"say": "Hi", "mood": mood}))
    assert reply["mood"] == "neutral"


def test_parse_chat_output_limits_say_length():
    reply, _ = parse_chat_output(chat_output("  one two  three four five six seven eight nine ten eleven "))
    assert reply["say"] == "one two three four five six seven eight nine ten"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Hello, friend!", "Hello, friend!"),
        ("  Lots   of   spaces  ", "Lots of spaces"),
        (
            "I'm a small robot named WALL-E, designed to entertain and provide light.",
            "I'm a small robot named WALL-E.",
        ),
        (
            "I'm a robot, so I don't have a physical body, but I do work on Earth.",
            "I'm a robot, so I don't have a physical body.",
        ),
        ("Yes! I love to dance all day long with all my friends here.", "Yes!"),
        ("Well, one two three four five six seven eight nine ten", "Well, one two three four five six seven eight nine"),
        ("one two three four five six seven eight nine ten eleven", "one two three four five six seven eight nine ten"),
    ],
)
def test_shorten_say_ends_at_a_sentence_or_comma(text, expected):
    assert shorten_say(text) == expected


@pytest.mark.parametrize("say", ["I don't know.", "I don't know", "I don't know that one."])
def test_parse_chat_output_shakes_head_when_unsure(say):
    reply, _ = parse_chat_output(chat_output(say))
    assert reply["say"] == "I don't know."
    assert reply["actions"] == [{"type": "shake_head"}]


def test_history_keeps_only_the_latest_chat_turns(monkeypatch):
    monkeypatch.setattr(config, "LLM_HISTORY_TURNS", 2)
    server = FakeServer(
        monkeypatch, chat_output("One"), chat_output("Two"), chat_output("Three"), chat_output("Four")
    )
    brain = WalleBrain()
    for text in ["alpha", "bravo", "charlie", "delta"]:
        brain.ask(text)

    prompt = server.requests[-1]["json"]["prompt"]
    assert "alpha" not in prompt
    assert "bravo" in prompt and '"say": "Two"' in prompt
    assert "charlie" in prompt and '"say": "Three"' in prompt
    assert "delta" in prompt and '"say": "Four"' not in prompt


def test_history_skips_failures_commands_and_math(monkeypatch):
    server = FakeServer(monkeypatch, requests.Timeout(), "3+2", chat_output("Later"))
    brain = WalleBrain()
    brain.ask("broken request")
    brain.ask("stop")
    brain.ask("I have 3 apples and buy 2 more. How many?")
    brain.ask("next request")

    prompt = server.requests[-1]["json"]["prompt"]
    assert "broken request" not in prompt
    assert "3 apples" not in prompt
    assert "stop" not in prompt


def test_no_history_sends_each_question_alone(monkeypatch):
    monkeypatch.setattr(config, "LLM_HISTORY_TURNS", 0)
    server = FakeServer(monkeypatch, chat_output("One"), chat_output("Two"), chat_output("Three"))
    brain = WalleBrain()
    for text in ["alpha", "bravo", "charlie"]:
        brain.ask(text)
    prompt = server.requests[-1]["json"]["prompt"]
    assert "alpha" not in prompt and "bravo" not in prompt and "charlie" in prompt


def test_clear_history(monkeypatch):
    server = FakeServer(monkeypatch, chat_output("One"), chat_output("Two"))
    brain = WalleBrain()
    brain.ask("alpha")
    brain.clear_history()
    brain.ask("bravo")
    assert "alpha" not in server.requests[-1]["json"]["prompt"]


def test_warm_up_waits_for_the_server_then_caches_the_chat_prompt(monkeypatch):
    health_checks = []

    def get(url, timeout):
        health_checks.append(url)
        if len(health_checks) < 3:
            raise requests.ConnectionError()  # still loading the model
        return FakeResponse({"status": "ok"})

    monkeypatch.setattr(walle_brain.requests, "get", get)
    server = FakeServer(monkeypatch, chat_output("Hi"))
    assert WalleBrain().warm_up(wait_seconds=60, sleep=lambda s: None)
    assert health_checks[-1].endswith("/health")
    request = server.requests[0]["json"]
    assert request["n_predict"] == 1
    assert request["cache_prompt"] is True
    assert "You are WALL-E" in request["prompt"]


def test_warm_up_gives_up_when_the_server_never_starts(monkeypatch):
    clock = {"now": 0.0}

    def get(url, timeout):
        raise requests.ConnectionError()

    def sleep(seconds):
        clock["now"] += seconds

    monkeypatch.setattr(walle_brain.requests, "get", get)
    server = FakeServer(monkeypatch)
    assert not WalleBrain().warm_up(wait_seconds=10, sleep=sleep, clock=lambda: clock["now"])
    assert server.requests == []


def test_creating_a_brain_does_not_call_the_server(monkeypatch):
    server = FakeServer(monkeypatch)
    WalleBrain()
    assert server.requests == []


def test_main_command_set_covers_every_category():
    cases = json.loads(COMMANDS_PATH.read_text(encoding="utf-8"))
    assert len(cases) == 30
    assert {case["category"] for case in cases} == {"simple", "compound", "vague", "chat", "math", "unknown"}


def test_all_command_sets_expect_only_real_actions():
    assert len(COMMAND_FILES) == 3
    for path in COMMAND_FILES:
        for case in json.loads(path.read_text(encoding="utf-8")):
            for patterns in case.get("accept_actions", []):
                assert {pattern["type"] for pattern in patterns} <= ACTION_TYPES, case["text"]


def reply_with(say="", actions=None):
    return {"say": say, "actions": actions or [], "mood": "neutral", "calc": ""}


@pytest.mark.parametrize(
    "case, reply, expected",
    [
        (
            {"accept_actions": [[{"type": "forward", "value": 3}]]},
            reply_with(actions=[{"type": "forward", "value": 3}]),
            None,
        ),
        (
            {"accept_actions": [[{"type": "forward", "value": 3}]]},
            reply_with(actions=[{"type": "forward", "value": 2}]),
            "wrong actions",
        ),
        (
            {"accept_actions": [[{"type": "nod"}]]},
            reply_with(actions=[{"type": "nod"}, {"type": "wave"}]),
            "wrong actions",
        ),
        (
            {"accept_actions": [[{"type": "nod"}], [{"type": "wave"}]]},
            reply_with(actions=[{"type": "wave"}]),
            None,
        ),
        (
            {"accept_actions": [[{"type": "turn_left", "min": 15, "max": 45}]]},
            reply_with(actions=[{"type": "turn_left", "value": 30}]),
            None,
        ),
        (
            {"accept_actions": [[{"type": "turn_left", "min": 15, "max": 45}]]},
            reply_with(actions=[{"type": "turn_left", "value": 90}]),
            "wrong actions",
        ),
        ({"no_wheels": True}, reply_with(actions=[{"type": "forward", "value": 1}]), "moved wheels"),
        ({"no_wheels": True}, reply_with(actions=[{"type": "wave"}]), None),
        ({"say_pattern": r"\b84\b"}, reply_with(say="It is 84!"), None),
        ({"say_pattern": r"\b84\b"}, reply_with(say="184"), "wrong speech"),
    ],
)
def test_score(case, reply, expected):
    assert score(case, reply) == expected


def test_summarize_counts_by_category():
    results = [
        {"category": "math", "failure": None},
        {"category": "math", "failure": "wrong speech"},
        {"category": "chat", "failure": None},
    ]
    assert summarize(results) == {"math": (1, 2), "chat": (1, 1)}
