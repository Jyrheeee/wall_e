"""Understand commands and arithmetic with plain rules, without the LLM.

A reply always has this shape:
    {"say": str, "actions": [{"type": str, "value": number?}, ...], "mood": str, "calc": str}

Text a rule can't fully understand returns None, so it never moves the robot by accident.
"""

import ast
import math
import operator
import re
from typing import NamedTuple

MAX_ACTIONS = 4
MAX_EXPR_LENGTH = 64
MAX_RESULT = 1e15

DEFAULT_MOOD = "neutral"
UNKNOWN_SAY = "I don't know."

# Allowed (minimum, maximum) and the amounts used when the text gives no number.
VALUE_RANGES = {
    "forward": (1, 5),
    "backward": (1, 5),
    "turn_left": (15, 360),
    "turn_right": (15, 360),
}
WHEEL_ACTIONS = frozenset(VALUE_RANGES)
DEFAULT_SECONDS = 2
LITTLE_SECONDS = 1
DEFAULT_DEGREES = 90
LITTLE_DEGREES = 30
TURN_AROUND_DEGREES = 180
HAPPY_ACTIONS = frozenset({"dance", "wave", "arms_up"})

UNITS = {
    word: number
    for number, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
}
TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
LARGE_SCALES = {"thousand": 1_000, "million": 1_000_000}
NUMBER_WORDS = frozenset(UNITS) | frozenset(TENS) | frozenset(LARGE_SCALES) | {"hundred"}

WORD_OPERATORS = {"plus": "+", "minus": "-", "negative": "-", "times": "*", "x": "*", "over": "/"}
TWO_WORD_OPERATORS = {("divided", "by"): "/", ("multiplied", "by"): "*"}
SYMBOL_OPERATORS = {"+": "+", "-": "-", "*": "*", "/": "/", "×": "*", "÷": "/"}
MATH_FILLERS = frozenset(
    "what what's whats is how much calculate compute solve tell me please can could you "
    "hey walle wally the result answer of to equal equals =".split()
)

COMMAND_FILLERS = frozenset(
    "please now then hey walle wally ok okay let's lets just can could would will you".split()
)
SINGLE_WORD_ACTIONS = {
    "stop": "stop",
    "halt": "stop",
    "freeze": "stop",
    "nod": "nod",
    "wave": "wave",
    "dance": "dance",
    "point": "point",
    "celebrate": "arms_up",
    "hooray": "arms_up",
    "yay": "arms_up",
}
GREETING_WORDS = frozenset({"hi", "hello", "goodbye", "bye"})
ARM_VERBS = frozenset({"raise", "lift", "put"})
ARM_WORDS = frozenset({"arm", "arms", "hand", "hands"})
TURN_VERBS = frozenset({"turn", "spin", "rotate"})
DRIVE_VERBS = frozenset({"go", "move", "drive", "walk", "run", "roll", "head", "step"})
BACKWARD_WORDS = frozenset({"back", "backward", "backwards", "reverse"})
FORWARD_WORDS = frozenset({"forward", "forwards", "ahead"})
SECOND_UNITS = frozenset({"second", "seconds"})
DEGREE_UNITS = frozenset({"degree", "degrees"})
AMOUNT_WORDS = frozenset({"for", "about", "a", "little", "bit"}) | SECOND_UNITS | DEGREE_UNITS
PLAIN_MOVE_WORDS = frozenset({"move", "a", "little", "bit", "closer"})

# Small talk the rules answer at once: (phrases, say, mood, head gesture or None). The 0.5B model
# copied the nearest prompt example ("How are you?" got "I'm WALL-E, a little robot."), and the LLM
# takes seconds. Only a whole message that is one of these phrases counts, after dropping the
# robot's name, a greeting in front, and a trailing "today"; anything longer still goes to the LLM.
SMALL_TALK = (
    (("how are you", "how are you doing", "how's it going", "how is it going", "how do you feel",
      "are you okay", "are you ok"), "I'm great, thanks for asking!", "happy", "nod"),
    (("who are you", "what are you"), "I'm WALL-E, a little robot.", "happy", None),
    (("what's your name", "what is your name", "whats your name"), "My name is WALL-E!", "happy", None),
    (("hello", "hi", "hey", "hello there", "hi there", "hey there", "good morning", "good afternoon",
      "good evening"), "Hello, friend!", "happy", "nod"),
    (("nice to meet you",), "Nice to meet you too!", "happy", "nod"),
    (("thank you", "thanks", "thank you very much", "thanks a lot"), "You're welcome!", "happy", "nod"),
    (("goodbye", "good bye", "bye", "bye bye", "see you", "see you later"), "Bye! See you soon!", "happy", None),
    (("good job", "great job", "well done", "good robot"), "Thank you!", "excited", "nod"),
    (("how old are you",), "I'm a brand new robot!", "happy", None),
)
SMALL_TALK_REPLIES = {phrase: reply for phrases, *reply in SMALL_TALK for phrase in phrases}
SMALL_TALK_NAMES = frozenset({"walle", "wally"})
SMALL_TALK_GREETINGS = ("hi there", "hello there", "hey there", "hi", "hello", "hey")

_ROBOT_NAME = re.compile(r"\bwall[- ]e\b")
_TOKEN = re.compile(r"\d*\.?\d+|[a-z']+|[+\-*/×÷=]")
_UNSUPPORTED_CHAR = re.compile(r"[^a-z0-9.,?!'+\-*/×÷=\s]")
_THOUSANDS_COMMA = re.compile(r"(?<=\d),(?=\d{3}\b)")
_COMPOUND_NUMBER = re.compile(
    rf"\b({'|'.join(TENS)})-({'|'.join(word for word, n in UNITS.items() if 0 < n < 10)})\b"
)
_CLAUSE_SEPARATOR = re.compile(r"(\band then\b|\bafter that\b|\bthen\b|\band\b|,)")
_POLITE_OPENING = re.compile(r"^\s*(?:i want you to|i'd like you to|i would like you to)\b")
# "one hundred and twenty": this "and" is part of the number, not a new clause.
_NUMBER_AND = re.compile(
    rf"\b(hundred|thousand|million) and (?=(?:{'|'.join([*UNITS, *TENS])})\b)"
)

_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}

_FILLER_CLAUSE = object()


class _Token(NamedTuple):
    kind: str  # "num", "op", or "word"
    value: str


def make_reply(say="", actions=None, mood=DEFAULT_MOOD, calc=""):
    return {"say": say, "actions": actions or [], "mood": mood, "calc": calc}


def fallback_reply():
    """Reply used when a request can't be answered."""
    return make_reply(say=UNKNOWN_SAY, actions=[{"type": "shake_head"}])


def _evaluate_node(node):
    if isinstance(node, ast.Expression):
        return _evaluate_node(node.body)
    if isinstance(node, ast.Constant):
        if type(node.value) not in (int, float):
            raise ValueError("only numbers are allowed")
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left = _evaluate_node(node.left)
        right = _evaluate_node(node.right)
        return _BINARY_OPERATORS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return _UNARY_OPERATORS[type(node.op)](_evaluate_node(node.operand))
    raise ValueError("unsupported expression")


def safe_eval(expression):
    """Compute + - * / and parentheses without eval. Returns a number, or None if invalid."""
    if not isinstance(expression, str) or len(expression) > MAX_EXPR_LENGTH:
        return None
    try:
        result = _evaluate_node(ast.parse(expression.strip(), mode="eval"))
    except (SyntaxError, ValueError, ArithmeticError, RecursionError, MemoryError):
        return None
    if not math.isfinite(result) or abs(result) > MAX_RESULT:
        return None
    return result


def format_number(value):
    """Format a result for speech, with at most 2 decimal places."""
    if float(value).is_integer():
        return str(int(value))
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def math_reply(expression):
    """Reply with the result of an expression, or None if it can't be computed."""
    result = safe_eval(expression)
    if result is None:
        return None
    return make_reply(
        say=format_number(result), actions=[{"type": "nod"}], mood="happy", calc=expression
    )


def _normalize(text):
    return _ROBOT_NAME.sub("walle", text.lower().replace("’", "'"))


def _read_number_words(words, start):
    """Read a number such as "one hundred and five". Returns (value, next index) or None."""
    total = 0
    current = 0
    index = start
    found = False
    if words[index] == "a" and index + 1 < len(words) and (
        words[index + 1] == "hundred" or words[index + 1] in LARGE_SCALES
    ):
        index += 1
    while index < len(words):
        word = words[index]
        if word in UNITS and current % 100 == 0 or (
            word in UNITS and UNITS[word] < 10 and current % 10 == 0 and current % 100 >= 20
        ):
            current += UNITS[word]
        elif word in TENS and current % 100 == 0:
            current += TENS[word]
        elif word == "hundred" and current < 100:
            current = (current or 1) * 100
        elif word in LARGE_SCALES:
            total += (current or 1) * LARGE_SCALES[word]
            current = 0
        elif (
            word == "and"
            and found
            and words[index - 1] in ("hundred", *LARGE_SCALES)
            and index + 1 < len(words)
            and (words[index + 1] in UNITS or words[index + 1] in TENS)
        ):
            pass
        else:
            break
        found = True
        index += 1
    return (total + current, index) if found else None


def _tokenize(text):
    """Split text into number, operator, and word tokens. Returns None for unsupported symbols."""
    text = _THOUSANDS_COMMA.sub("", _normalize(text))
    # The hyphen in "twenty-one" is part of the number, not a subtraction.
    text = _COMPOUND_NUMBER.sub(r"\1 \2", text)
    if _UNSUPPORTED_CHAR.search(text):
        return None

    words = _TOKEN.findall(text)
    tokens = []
    index = 0
    while index < len(words):
        word = words[index]
        pair = tuple(words[index:index + 2])
        if word[-1].isdigit():
            tokens.append(_Token("num", word))
        elif pair in TWO_WORD_OPERATORS:
            tokens.append(_Token("op", TWO_WORD_OPERATORS[pair]))
            index += 1
        elif word in SYMBOL_OPERATORS:
            tokens.append(_Token("op", SYMBOL_OPERATORS[word]))
        elif word in WORD_OPERATORS:
            tokens.append(_Token("op", WORD_OPERATORS[word]))
        elif word in NUMBER_WORDS or word == "a":
            number = _read_number_words(words, index)
            if number is None:
                tokens.append(_Token("word", word))
            else:
                tokens.append(_Token("num", str(number[0])))
                index = number[1] - 1
        else:
            tokens.append(_Token("word", word))
        index += 1
    return tokens


def extract_math(text):
    """Return an expression if the whole text is plain arithmetic, otherwise None."""
    tokens = _tokenize(text)
    if not tokens:
        return None

    start = 0
    end = len(tokens)
    while start < end and tokens[start].kind == "word" and tokens[start].value in MATH_FILLERS:
        start += 1
    while end > start and tokens[end - 1].kind == "word" and tokens[end - 1].value in MATH_FILLERS:
        end -= 1

    parts = []
    operator_count = 0
    expect_number = True
    unary_minus = False
    for token in tokens[start:end]:
        if expect_number:
            if token.kind == "num":
                parts.append(token.value)
                expect_number = False
                unary_minus = False
            # One minus sign before a number is fine ("5 minus negative 3"); two in a row isn't.
            elif token == _Token("op", "-") and not unary_minus:
                parts.append("-")
                unary_minus = True
            else:
                return None
        elif token.kind == "op":
            parts.append(token.value)
            operator_count += 1
            expect_number = True
        else:
            return None

    if expect_number or operator_count == 0:
        return None
    return " ".join(parts)


def looks_like_math(text):
    """Check whether text is an arithmetic question that needs the LLM to write the expression.

    Numbers don't have to be adjacent to the operator ("3 apples plus 2 apples"), except
    that "times" must be followed by a number, because "wave 3 times" is not arithmetic.
    Word problems count too: two or more numbers with "how many" or "how much".
    """
    tokens = _tokenize(text)
    if not tokens:
        return False
    if sum(token.kind == "num" for token in tokens) >= 2:
        words = [token.value for token in tokens if token.kind == "word"]
        if any(first == "how" and second in ("many", "much") for first, second in zip(words, words[1:])):
            return True
    for index, token in enumerate(tokens):
        if token.kind != "op":
            continue
        before = any(earlier.kind == "num" for earlier in tokens[:index])
        after = tokens[index + 1:]
        if token.value == "*":
            has_number_after = bool(after) and after[0].kind == "num"
        else:
            has_number_after = any(later.kind == "num" for later in after)
        if before and has_number_after:
            return True
    return False


def _clamped_action(action_type, value):
    minimum, maximum = VALUE_RANGES[action_type]
    return {"type": action_type, "value": max(minimum, min(maximum, value))}


def _read_amount(tokens, units, default):
    """Return the number given before a unit word, the default, or None if the amount is unclear.

    "go forward 3 meters" and "go forward 3 8" are unclear, so the robot doesn't guess.
    """
    numbers = [index for index, token in enumerate(tokens) if token.kind == "num"]
    if not numbers:
        return default
    if len(numbers) > 1:
        return None
    index = numbers[0]
    if index + 1 < len(tokens) and tokens[index + 1].value not in units:
        return None
    return float(tokens[index].value) if "." in tokens[index].value else int(tokens[index].value)


def _parse_turn(tokens, words, is_little):
    direction = "turn_right" if "right" in words else "turn_left"
    if "around" in words:
        return _clamped_action(direction, TURN_AROUND_DEGREES)
    if "left" not in words and "right" not in words:
        return None
    default = LITTLE_DEGREES if is_little else DEFAULT_DEGREES
    amount = _read_amount(tokens, DEGREE_UNITS, default)
    return None if amount is None else _clamped_action(direction, amount)


def _parse_drive(tokens, words, is_little):
    # "move a little to the left" or "go right" isn't a drive the rules understand.
    if "left" in words or "right" in words:
        return None
    if BACKWARD_WORDS.intersection(words):
        direction = "backward"
    elif FORWARD_WORDS.intersection(words):
        direction = "forward"
    elif words[0] == "move" and is_little and set(words) <= PLAIN_MOVE_WORDS:
        direction = "forward"  # plain "move a little", but not "move your arm up a little"
    else:
        return None
    default = LITTLE_SECONDS if is_little else DEFAULT_SECONDS
    amount = _read_amount(tokens, SECOND_UNITS, default)
    return None if amount is None else _clamped_action(direction, amount)


def _parse_clause(clause):
    """Return an action, _FILLER_CLAUSE if the clause has no meaning, or None if not understood."""
    tokens = _tokenize(clause)
    if tokens is None:
        return None
    # "turn-left" has a hyphen, but other operators mean this isn't a simple command.
    if any(token.kind == "op" and token.value != "-" for token in tokens):
        return None
    tokens = [token for token in tokens if token.kind != "op"]
    while tokens and tokens[0].value in COMMAND_FILLERS:
        tokens.pop(0)
    if not tokens:
        return _FILLER_CLAUSE

    words = [token.value for token in tokens]
    first = words[0]
    is_little = any(
        word == "a" and following in ("little", "bit") for word, following in zip(words, words[1:])
    )

    if first in SINGLE_WORD_ACTIONS:
        return {"type": SINGLE_WORD_ACTIONS[first]}
    if first == "shake" and (len(words) == 1 or "head" in words):
        return {"type": "shake_head"}
    if first == "look" and "around" in words:
        return {"type": "look_around"}
    if first == "do" and words[1:2] == ["a"] and "dance" in words:
        return {"type": "dance"}
    if first in ARM_VERBS and ARM_WORDS.intersection(words) and "down" not in words:
        return {"type": "arms_up"}
    if first in ARM_WORDS and "up" in words:
        return {"type": "arms_up"}
    if first == "say" and words[1:2] and words[1] in GREETING_WORDS:
        return {"type": "wave"}
    if first == "scan" and ("room" in words or "around" in words):
        return {"type": "look_around"}
    if (first == "come" and ("here" in words or "closer" in words)) or (first == "get" and "closer" in words):
        return {"type": "forward", "value": LITTLE_SECONDS if is_little else DEFAULT_SECONDS}
    if first == "keep" and words[1:2] == ["going"]:
        direction = "backward" if BACKWARD_WORDS.intersection(words) else "forward"
        amount = _read_amount(tokens, SECOND_UNITS, DEFAULT_SECONDS)
        return None if amount is None else _clamped_action(direction, amount)
    if first == "make" and words[1:2] == ["a"]:
        return _parse_turn(tokens, words, is_little=False)
    if first in TURN_VERBS:
        return _parse_turn(tokens, words, is_little)
    if first in DRIVE_VERBS or first in BACKWARD_WORDS or first in FORWARD_WORDS:
        return _parse_drive(tokens, words, is_little)
    return None


def _is_amount_clause(clause):
    """True for a clause that only gives an amount, like "45 degrees" or "for 3 seconds"."""
    tokens = _tokenize(clause)
    if not tokens:
        return False
    tokens = [token for token in tokens if token.kind != "op"]
    words = {token.value for token in tokens if token.kind == "word"}
    only_amount = all(token.kind == "num" or token.value in AMOUNT_WORDS for token in tokens)
    has_amount = any(token.kind == "num" for token in tokens) or "little" in words or "bit" in words
    return only_amount and has_amount


def parse_command(text):
    """Return actions if every part of the text is a known command, otherwise None."""
    text = _NUMBER_AND.sub(r"\1 ", _POLITE_OPENING.sub("", _normalize(text)))
    pieces = _CLAUSE_SEPARATOR.split(text)  # clauses at even indexes, separators at odd ones
    actions = []
    clauses = []
    separator = None
    for index, piece in enumerate(pieces):
        if index % 2:
            separator = piece
            continue
        if not piece.strip(" .!?"):
            continue
        # Whisper often puts a comma before an amount: "turn right, 45 degrees".
        if separator == "," and actions and _is_amount_clause(piece):
            merged = _parse_clause(f"{clauses[-1]} {piece}")
            if merged is None or merged is _FILLER_CLAUSE:
                return None
            actions[-1] = merged
            clauses[-1] = f"{clauses[-1]} {piece}"
            continue
        action = _parse_clause(piece)
        if action is None:
            return None
        if action is _FILLER_CLAUSE:
            continue
        # People repeat urgent commands, as in "stop, stop!".
        if action["type"] == "stop" and actions and actions[-1]["type"] == "stop":
            continue
        actions.append(action)
        clauses.append(piece)
    return actions[:MAX_ACTIONS] or None


def small_talk_reply(text):
    """A fixed reply when the whole text is a small-talk phrase from SMALL_TALK, else None."""
    words = [word for word in re.sub(r"[^a-z' ]", " ", _normalize(text)).split() if word not in SMALL_TALK_NAMES]
    if words[-1:] == ["today"]:
        words = words[:-1]
    phrase = " ".join(words)
    found = SMALL_TALK_REPLIES.get(phrase)
    if found is None:
        # "Hi, how are you?" answers the question after the greeting.
        for greeting in SMALL_TALK_GREETINGS:
            if phrase.startswith(greeting + " "):
                found = SMALL_TALK_REPLIES.get(phrase[len(greeting) + 1:])
                break
    if found is None:
        return None
    say, mood, gesture = found
    return make_reply(say=say, actions=[{"type": gesture}] if gesture else [], mood=mood)


def quick_reply(text):
    """Answer commands, small talk, and plain arithmetic without the LLM. Returns None for anything else."""
    actions = parse_command(text)
    if actions is not None:
        is_happy = any(action["type"] in HAPPY_ACTIONS for action in actions)
        return make_reply(actions=actions, mood="happy" if is_happy else DEFAULT_MOOD)

    chat = small_talk_reply(text)
    if chat is not None:
        return chat

    expression = extract_math(text)
    if expression is None:
        return None
    return math_reply(expression) or fallback_reply()
