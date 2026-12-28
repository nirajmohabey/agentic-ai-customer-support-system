"""Run every analyst label, including the context-dependent example."""
import pytest

from src.agents.router_agent import RouterAgent
from src.evaluation.run_eval import load_cases
from src.memory.store import SessionMemory


@pytest.mark.parametrize("case", load_cases(), ids=lambda case: case["query"])
def test_bundled_examples(case):
    router = RouterAgent()
    decision = router.route(case["query"])
    if case["query"] == "Still waiting on that thing from Tuesday":
        assert (decision.intent, decision.selected_tool) == ("unknown", "none")
        history = SessionMemory()
        history.record_tool_output("account_lookup", {
            "ok": True, "record_type": "order", "data": {"order_id": "ORD000003"}
        })
        decision = router.route(case["query"], history)
        assert decision.tool_input["identifier"] == "ORD000003"
    assert (decision.intent, decision.selected_tool) == (case["expected_intent"], case["expected_tool"])
