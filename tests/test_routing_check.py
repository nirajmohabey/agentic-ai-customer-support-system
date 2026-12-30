"""The routing check must be able to fail CI."""
import pytest

from src.evaluation import run_eval


def test_current_router_passes():
    assert run_eval.main() == 0


@pytest.mark.parametrize("field", ["expected_intent", "expected_tool"])
def test_two_misses_fail(monkeypatch, field):
    cases = run_eval.load_cases()
    correct = [case for case in cases if "Tuesday" not in case["query"]]
    correct[0][field] = "something_else"
    monkeypatch.setattr(run_eval, "load_cases", lambda: cases)
    assert run_eval.main() == 1
