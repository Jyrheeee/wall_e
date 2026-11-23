"""Score command accuracy and latency against a running llama-server.

Usage:
    python -m walle.tests.eval_llm [--commands FILE] [--history] [--output FILE]
"""

import argparse
import json
import re
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

import requests

from walle import config
from walle.llm.rules import WHEEL_ACTIONS, quick_reply
from walle.llm.walle_brain import WalleBrain

TESTS_DIR = Path(__file__).parent
COMMANDS_PATH = TESTS_DIR / "commands.json"


def _action_matches(pattern, action):
    if pattern["type"] != action["type"]:
        return False
    if "value" in pattern:
        return action.get("value") == pattern["value"]
    if "min" in pattern:
        return pattern["min"] <= action.get("value", pattern["min"] - 1) <= pattern["max"]
    return True


def _actions_match(patterns, actions):
    return len(patterns) == len(actions) and all(map(_action_matches, patterns, actions))


def score(case, reply):
    """Return None if the reply is correct, otherwise the reason it failed."""
    actions = reply["actions"]
    if "accept_actions" in case and not any(
        _actions_match(patterns, actions) for patterns in case["accept_actions"]
    ):
        return "wrong actions"
    if case.get("no_wheels") and any(action["type"] in WHEEL_ACTIONS for action in actions):
        return "moved wheels"
    if "say_pattern" in case and not re.search(case["say_pattern"], reply["say"]):
        return "wrong speech"
    return None


def summarize(results):
    """Group results by category. Returns {category: (correct, total)} in first-seen order."""
    totals = defaultdict(lambda: [0, 0])
    for result in results:
        totals[result["category"]][0] += result["failure"] is None
        totals[result["category"]][1] += 1
    return {category: tuple(counts) for category, counts in totals.items()}


def run(cases, url, keep_history):
    results = []
    brain = WalleBrain(url=url)
    for case in cases:
        if not keep_history:
            brain.clear_history()
        uses_llm = quick_reply(case["text"]) is None
        start = time.perf_counter()
        reply = brain.ask(case["text"])
        seconds = time.perf_counter() - start
        results.append(
            {
                "category": case["category"],
                "text": case["text"],
                "reply": reply,
                "failure": score(case, reply),
                "uses_llm": uses_llm,
                "seconds": seconds,
            }
        )
    return results


def print_report(results):
    print(f"{'category':<10} {'correct':>9} {'accuracy':>9}")
    summary = summarize(results)
    for category, (correct, total) in summary.items():
        print(f"{category:<10} {f'{correct}/{total}':>9} {correct / total:>9.0%}")
    correct = sum(counts[0] for counts in summary.values())
    print(f"{'total':<10} {f'{correct}/{len(results)}':>9} {correct / len(results):>9.0%}")

    llm_times = [result["seconds"] for result in results if result["uses_llm"]]
    print(f"\nLLM calls: {len(llm_times)} of {len(results)}")
    if llm_times:
        print(f"LLM latency: median {statistics.median(llm_times):.2f}s, max {max(llm_times):.2f}s")

    failures = [result for result in results if result["failure"]]
    if failures:
        print("\nFailures:")
    for result in failures:
        print(f"  [{result['category']}] {result['text']}")
        print(f"    {result['failure']}: {json.dumps(result['reply'], ensure_ascii=False)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=config.LLM_URL)
    parser.add_argument("--commands", type=Path, default=COMMANDS_PATH)
    parser.add_argument("--history", action="store_true", help="keep history between commands")
    parser.add_argument("--output", type=Path, help="save detailed results as JSON")
    args = parser.parse_args()

    try:
        requests.get(f"{args.url}/health", timeout=5).raise_for_status()
    except requests.RequestException as error:
        sys.exit(f"llama-server isn't ready at {args.url}: {error}")

    cases = json.loads(args.commands.read_text(encoding="utf-8"))
    results = run(cases, args.url, args.history)
    print_report(results)
    if args.output:
        args.output.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
