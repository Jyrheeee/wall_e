import pytest

from walle.llm.rules import (
    extract_math,
    fallback_reply,
    format_number,
    looks_like_math,
    math_reply,
    parse_command,
    quick_reply,
    safe_eval,
)


@pytest.mark.parametrize(
    "expression, expected",
    [
        ("12*7", 84),
        ("12 * 7", 84),
        ("2 + 3 * 4", 14),
        ("(2 + 3) * 4", 20),
        ("10 / 4", 2.5),
        ("-3 + 5", 2),
        ("5 - -3", 8),
        ("1.5 * 2", 3),
    ],
)
def test_safe_eval_computes_arithmetic(expression, expected):
    assert safe_eval(expression) == expected


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "12 *",
        "1 / 0",
        "2 ** 9",
        "7 // 2",
        "7 % 2",
        "1 << 40",
        "True + 1",
        "1j * 2",
        "'a' * 3",
        "abs(-1)",
        "__import__('os').system('echo hacked')",
        "(1).real",
        "[1, 2]",
        "012",
        "(" * 60,
        "1" * 100,
        "999999999 * 999999999",
        None,
        12,
    ],
)
def test_safe_eval_rejects_anything_else(expression):
    assert safe_eval(expression) is None


@pytest.mark.parametrize(
    "value, expected",
    [
        (84, "84"),
        (84.0, "84"),
        (2.5, "2.5"),
        (1 / 3, "0.33"),
        (0.1 + 0.2, "0.3"),
        (99.999, "100"),
        (-0.001, "0"),
        (-3, "-3"),
    ],
)
def test_format_number(value, expected):
    assert format_number(value) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("what is 12 times 7?", "12 * 7"),
        ("What's 5 plus 3", "5 + 3"),
        ("12 x 7", "12 * 7"),
        ("12x7", "12 * 7"),
        ("12 × 7", "12 * 7"),
        ("20 divided by 4", "20 / 4"),
        ("3 multiplied by 4", "3 * 4"),
        ("12-7", "12 - 7"),
        ("how much is 1,000 minus 1", "1000 - 1"),
        ("what is twelve times seven", "12 * 7"),
        ("what is twenty-one plus one", "21 + 1"),
        ("one hundred and five minus five", "105 - 5"),
        ("a hundred plus two thousand", "100 + 2000"),
        ("what is minus 3 plus 2", "- 3 + 2"),
        ("5 times negative 3", "5 * - 3"),
        ("can you tell me what 5 plus 3 is, please?", "5 + 3"),
        ("what is 2 plus 3 times 4", "2 + 3 * 4"),
        ("5 + 3 =", "5 + 3"),
        ("what is 5 minus negative 3", "5 - - 3"),
    ],
)
def test_extract_math_finds_expression(text, expected):
    assert extract_math(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "what is 7",
        "what is 12 times",
        "go forward 3 seconds",
        "turn left 90 degrees",
        "wave 3 times",
        "how are you?",
        "what is love",
        "twelve seven",
        "5 % 3",
        "2 ^ 3",
        "what is 3 squared",
        "if I have 3 apples and eat 1",
        "3 apples plus 2 apples",
        "small elephant plus 2",
        "minus negative 3 plus 1",
    ],
)
def test_extract_math_leaves_everything_else(text):
    assert extract_math(text) is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("what is 12 times 7", True),
        ("3 apples plus 2 apples", True),
        ("I have 3 apples and buy 2 more. How many apples do I have?", True),
        ("If I have 10 cookies and eat 4, how much is left?", True),
        ("how many times did you turn", False),
        ("go forward 3 seconds and turn left 90 degrees", False),
        ("wave 3 times", False),
        ("go forward 3 times then turn left 90 degrees", False),
        ("go forward 3 seconds", False),
        ("turn left and dance", False),
        ("how are you", False),
        ("wall email", False),
    ],
)
def test_looks_like_math(text, expected):
    assert looks_like_math(text) is expected


@pytest.mark.parametrize(
    "text, actions",
    [
        ("stop", [{"type": "stop"}]),
        ("Stop!", [{"type": "stop"}]),
        ("stop, stop!", [{"type": "stop"}]),
        ("please stop now", [{"type": "stop"}]),
        ("Hey WALL-E, stop.", [{"type": "stop"}]),
        ("forward", [{"type": "forward", "value": 2}]),
        ("backward", [{"type": "backward", "value": 2}]),
        ("Go forward.", [{"type": "forward", "value": 2}]),
        ("go back", [{"type": "backward", "value": 2}]),
        ("back up", [{"type": "backward", "value": 2}]),
        ("Drive ahead for 5 seconds.", [{"type": "forward", "value": 5}]),
        ("Can you go forward for three seconds?", [{"type": "forward", "value": 3}]),
        ("I want you to go backward for 2.5 seconds", [{"type": "backward", "value": 2.5}]),
        ("Move a little.", [{"type": "forward", "value": 1}]),
        ("Back up a little.", [{"type": "backward", "value": 1}]),
        ("Turn left.", [{"type": "turn_left", "value": 90}]),
        ("turn-right", [{"type": "turn_right", "value": 90}]),
        ("Turn to your left.", [{"type": "turn_left", "value": 90}]),
        ("Turn right 45 degrees.", [{"type": "turn_right", "value": 45}]),
        ("Turn left ninety degrees.", [{"type": "turn_left", "value": 90}]),
        ("Spin right a little bit.", [{"type": "turn_right", "value": 30}]),
        ("Turn a little to the left.", [{"type": "turn_left", "value": 30}]),
        ("Turn around.", [{"type": "turn_left", "value": 180}]),
        ("Turn around to the right.", [{"type": "turn_right", "value": 180}]),
        ("Let's dance!", [{"type": "dance"}]),
        ("Wave!", [{"type": "wave"}]),
        ("Nod your head.", [{"type": "nod"}]),
        ("Shake your head.", [{"type": "shake_head"}]),
        ("Look around the room.", [{"type": "look_around"}]),
        ("Raise both of your arms.", [{"type": "arms_up"}]),
        ("Point at the door.", [{"type": "point"}]),
        ("Stop moving.", [{"type": "stop"}]),
        ("Walk forward.", [{"type": "forward", "value": 2}]),
        ("Roll ahead for 3 seconds.", [{"type": "forward", "value": 3}]),
        ("Head back.", [{"type": "backward", "value": 2}]),
        ("Do a dance.", [{"type": "dance"}]),
        ("Do a little dance.", [{"type": "dance"}]),
        ("Hands up!", [{"type": "arms_up"}]),
        ("Arms up.", [{"type": "arms_up"}]),
        ("Raise your hands.", [{"type": "arms_up"}]),
        ("Come here.", [{"type": "forward", "value": 2}]),
        ("Come closer.", [{"type": "forward", "value": 2}]),
        ("Get closer to me.", [{"type": "forward", "value": 2}]),
        ("Come a little closer.", [{"type": "forward", "value": 1}]),
        ("Step back.", [{"type": "backward", "value": 2}]),
        ("Step forward a bit.", [{"type": "forward", "value": 1}]),
        ("Make a left.", [{"type": "turn_left", "value": 90}]),
        ("Make a right.", [{"type": "turn_right", "value": 90}]),
        ("Keep going.", [{"type": "forward", "value": 2}]),
        ("Keep going backward for 3 seconds.", [{"type": "backward", "value": 3}]),
        ("Halt!", [{"type": "stop"}]),
        ("Freeze!", [{"type": "stop"}]),
        ("Say hi to my friend.", [{"type": "wave"}]),
        ("Say hello.", [{"type": "wave"}]),
        ("Say goodbye.", [{"type": "wave"}]),
        ("Scan the room.", [{"type": "look_around"}]),
        ("Let's celebrate!", [{"type": "arms_up"}]),
        ("Hooray!", [{"type": "arms_up"}]),
        ("Move a little closer.", [{"type": "forward", "value": 1}]),
        ("Turn left one hundred and twenty degrees.", [{"type": "turn_left", "value": 120}]),
    ],
)
def test_parse_command_understands_single_commands(text, actions):
    assert parse_command(text) == actions


@pytest.mark.parametrize(
    "text, types",
    [
        ("Turn left and dance.", ["turn_left", "dance"]),
        ("Wave and then nod.", ["wave", "nod"]),
        ("Point, nod, then wave.", ["point", "nod", "wave"]),
        ("Dance after that wave", ["dance", "wave"]),
        ("stop and dance", ["stop", "dance"]),
        ("Hey WALL-E, turn left and go forward", ["turn_left", "forward"]),
    ],
)
def test_parse_command_keeps_order_of_compound_commands(text, types):
    assert [action["type"] for action in parse_command(text)] == types


@pytest.mark.parametrize(
    "text, actions",
    [
        (
            "turn right, 45 degrees, and go backward for 3 seconds.",
            [{"type": "turn_right", "value": 45}, {"type": "backward", "value": 3}],
        ),
        ("Go forward, for 3 seconds.", [{"type": "forward", "value": 3}]),
        ("Turn left, a little.", [{"type": "turn_left", "value": 30}]),
        ("Go forward, three seconds, then wave.", [{"type": "forward", "value": 3}, {"type": "wave"}]),
    ],
)
def test_parse_command_joins_an_amount_after_a_comma(text, actions):
    assert parse_command(text) == actions


@pytest.mark.parametrize(
    "text",
    [
        "Turn left, no wait.",
        "Go forward, free seconds.",
        "Turn left, 3 meters.",
        "Go forward and 3 seconds.",
        "3 seconds, go forward.",
    ],
)
def test_parse_command_refuses_unclear_comma_pieces(text):
    assert parse_command(text) is None


def test_parse_command_keeps_at_most_four_actions():
    actions = parse_command("wave, nod, point, dance, stop")
    assert [action["type"] for action in actions] == ["wave", "nod", "point", "dance"]


@pytest.mark.parametrize(
    "text, action",
    [
        ("go forward 99 seconds", {"type": "forward", "value": 5}),
        ("go backward 0 seconds", {"type": "backward", "value": 1}),
        ("turn left 5 degrees", {"type": "turn_left", "value": 15}),
        ("turn right 999 degrees", {"type": "turn_right", "value": 360}),
    ],
)
def test_parse_command_clamps_values(text, action):
    assert parse_command(text) == [action]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "please",
        "don't stop",
        "do not go forward",
        "I went back home yesterday",
        "Do you like turning left?",
        "Is it cold on the left?",
        "What is the right answer?",
        "How many times did you turn?",
        "turn left 3 times",
        "wave 3 times",
        "go forward 3 meters",
        "turn left 2 seconds",
        "go forward 3 8",
        "turn the music off",
        "go home",
        "put your arms down",
        "shake hands",
        "turn left and fly",
        "head up",
        "hands down",
        "run away",
        "do you dance",
        "come on",
        "don't freeze",
        "say something",
        "keep quiet",
        "keep going 3 meters",
        "make a wish",
        "make a sandwich",
        "get out",
        "I said hi",
        "Hooray, we won!",
        "move a little to the left",
        "move a little to the right",
        "move your arm up a little",
        "go left",
        "go back to the right",
        "how are you?",
        "what is 12 times 7",
    ],
)
def test_parse_command_refuses_anything_it_does_not_fully_understand(text):
    assert parse_command(text) is None


@pytest.mark.parametrize("name", ["wall-e", "Wall-E", "wall e", "WALL E", "walle", "wally"])
def test_robot_name_is_accepted(name):
    assert parse_command(f"{name}, stop") == [{"type": "stop"}]


def test_robot_name_does_not_match_inside_other_words():
    assert parse_command("small e") is None


def test_quick_reply_runs_commands_silently():
    assert quick_reply("Go forward.") == {
        "say": "",
        "actions": [{"type": "forward", "value": 2}],
        "mood": "neutral",
        "calc": "",
    }
    assert quick_reply("dance")["mood"] == "happy"


def test_quick_reply_answers_math():
    assert quick_reply("what is 12 times 7?") == {
        "say": "84",
        "actions": [{"type": "nod"}],
        "mood": "happy",
        "calc": "12 * 7",
    }


def test_quick_reply_shrugs_at_division_by_zero():
    assert quick_reply("what is 5 divided by 0") == fallback_reply()


@pytest.mark.parametrize("text", ["do you like music?", "move on", "I have 3 apples and buy 2 more. How many?", ""])
def test_quick_reply_leaves_everything_else_for_the_llm(text):
    assert quick_reply(text) is None


def test_math_reply_refuses_invalid_expression():
    assert math_reply("12 *") is None


def test_fallback_reply_is_not_shared_between_calls():
    reply = fallback_reply()
    reply["actions"].append({"type": "dance"})
    assert fallback_reply()["actions"] == [{"type": "shake_head"}]


from walle.llm.rules import SMALL_TALK, small_talk_reply


@pytest.mark.parametrize(
    "text, say",
    [
        ("How are you?", "I'm great, thanks for asking!"),
        ("How are you today, Wally?", "I'm great, thanks for asking!"),
        ("Hi, how are you?", "I'm great, thanks for asking!"),
        ("Hey WALL-E, how's it going?", "I'm great, thanks for asking!"),
        ("Who are you?", "I'm WALL-E, a little robot."),
        ("What's your name?", "My name is WALL-E!"),
        ("Hello there!", "Hello, friend!"),
        ("Hey Wall-E!", "Hello, friend!"),
        ("Good morning.", "Hello, friend!"),
        ("Thank you!", "You're welcome!"),
        ("Goodbye!", "Bye! See you soon!"),
        ("Good job, WALL-E!", "Thank you!"),
        ("How old are you?", "I'm a brand new robot!"),
    ],
)
def test_small_talk_gets_a_fixed_reply(text, say):
    reply = small_talk_reply(text)
    assert reply["say"] == say
    assert quick_reply(text) == reply


def test_small_talk_reply_shape():
    assert small_talk_reply("How are you?") == {
        "say": "I'm great, thanks for asking!", "actions": [{"type": "nod"}], "mood": "happy", "calc": "",
    }
    assert small_talk_reply("Who are you?")["actions"] == []
    assert small_talk_reply("Good job!")["mood"] == "excited"


@pytest.mark.parametrize(
    "text",
    [
        "How are you going to fix it?",
        "Who are you talking to?",
        "Thank you for nothing, what is love?",
        "Do you like music?",
        "hi there buddy",
        "",
    ],
)
def test_longer_messages_still_go_to_the_llm(text):
    assert small_talk_reply(text) is None


def test_say_hi_is_still_the_wave_command():
    assert quick_reply("say hi")["actions"] == [{"type": "wave"}]
    assert quick_reply("hi")["actions"] == [{"type": "nod"}]


def test_small_talk_moods_and_gestures_are_known():
    from walle.llm.walle_brain import MOODS

    for _, say, mood, gesture in SMALL_TALK:
        assert mood in MOODS and len(say.split()) <= 10
        assert gesture in (None, "nod", "shake_head", "look_around")
