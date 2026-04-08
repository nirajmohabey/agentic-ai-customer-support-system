"""
Evaluate router intent and tool selection against src/evaluation/dataset.json.
Run from project root: python -m src.evaluation.run_eval
"""
from __future__ import annotations

import json
from pathlib import Path

from src.agents.router_agent import RouterAgent


def load_cases() -> list:
    path = Path(__file__).resolve().parent / "dataset.json"
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def main() -> None:
    router = RouterAgent()
    cases = load_cases()
    intent_ok = 0
    tool_ok = 0
    n = len(cases)
    failures: list[tuple] = []

    for row in cases:
        q = row["query"]
        ei = row["expected_intent"]
        et = row["expected_tool"]
        d = router.route(q)
        i_ok = d.intent == ei
        t_ok = d.selected_tool == et
        if i_ok:
            intent_ok += 1
        if t_ok:
            tool_ok += 1
        if not i_ok or not t_ok:
            failures.append(
                (
                    q,
                    ei,
                    d.intent,
                    et,
                    d.selected_tool,
                    d.confidence_tier,
                    round(d.confidence, 3),
                )
            )

    print(f"Routing Accuracy: {intent_ok}/{n}")
    print(f"Tool Selection Accuracy: {tool_ok}/{n}")
    if failures:
        print(
            "\nMismatches (query | exp_i | got_i | exp_t | got_t | tier | conf):"
        )
        for f in failures:
            print("  ", f)


if __name__ == "__main__":
    main()
