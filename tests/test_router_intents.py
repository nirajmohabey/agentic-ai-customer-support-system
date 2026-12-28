"""Regression and paraphrase checks for offline routing and safe follow-ups."""

import pytest

from src.agents.router_agent import RouterAgent
from src.memory.store import SessionMemory


@pytest.fixture
def history():
    memory = SessionMemory()
    for kind, data in [
        ("customer", {"customer_id": "CUST002", "email": "prior@example.org"}),
        ("order", {"order_id": "ORD000003"}),
    ]:
        memory.record_tool_output(
            "account_lookup", {"ok": True, "record_type": kind, "data": data}
        )
    return memory


@pytest.mark.parametrize(
    "query",
    [
        "May I mail these shoes back?",
        "I am considering legal action.",
        "My parcel contained the incorrect size.",
        "The shirt arrived in the wrong colour.",
        "Please waive this delivery charge.",
        "I need a fee waiver.",
    ],
)
def test_policy_paraphrases(query):
    router = RouterAgent()
    decision = router.route(query)
    assert decision.intent == "policy_escalation"
    assert decision.selected_tool == "policy_handler"
    assert not router.is_low_confidence(decision)


@pytest.mark.parametrize(
    ("query", "kind", "identifier"),
    [
        ("What is the status of ord #7?", "order", "ORD000007"),
        ("Find CUST #8.", "customer", "CUST008"),
        ("Track (ord123456).", "order", "ORD123456"),
        ("My profile is CUST002", "customer", "CUST002"),
        ("Lookup XJohn.Doe@example.com", "customer", "xjohn.doe@example.com"),
        ("Find Ada+Shop@example.org.", "customer", "ada+shop@example.org"),
        ("Look up ord000001@example.org", "customer", "ord000001@example.org"),
        ("Show the same account", "customer", "prior@example.org"),
        ("Still waiting for that delivery", "order", "ORD000003"),
    ],
)
def test_whole_identifiers_and_followups(history, query, kind, identifier):
    decision = RouterAgent().route(query, history)
    assert decision.selected_tool == "account_lookup"
    assert decision.tool_input == {"lookup_kind": kind, "identifier": identifier}
    assert decision.confidence_tier == "high"


@pytest.mark.parametrize(
    "query",
    [
        "Can you combine our rewards accounts?",
        "Look up my account",
        "Customer ID CUST",
        "My account is CUST1",
        "Find CUST001x",
        "Find preCUST001",
        "Lookup CUST001 and CUST003",
        "My account is CUST001 or bob@example.net",
        "My account is john.doe@",
        "My account .john.doe@example.com",
        "Find +john.doe@example.com",
        "Find john.doe@example.com+",
        "Find john.doe@example.com@elsewhere",
        "My account john.doe@example.com or a@b.org",
        "Track my package",
        "Tracking ORD1",
        "Status of that order ORD000001X",
        "Track preORD000001",
        "Track ORD000001 or ORD000002",
        "Track ORD000001,ORD000002",
        "Track ORD000001 or ORD",
        "Track ORD000001 or CUST001",
        "Track that order #44",
    ],
)
def test_incomplete_or_conflicting_requests_cannot_reuse_history(history, query):
    router = RouterAgent()
    decision = router.route(query, history)
    assert decision.selected_tool == "account_lookup"
    assert decision.tool_input["identifier"] == ""
    assert not any(reason.startswith("context:") for reason in decision.explanation)
    assert decision.confidence_tier == "medium"
    assert not router.is_low_confidence(decision)


def test_vague_waiting_needs_context():
    decision = RouterAgent().route("Still waiting on that thing from last week")
    assert decision.intent == "unknown"
    assert decision.selected_tool == "none"


@pytest.mark.parametrize("query", ["Still waiting for a refund", "Can I cancel my order?"])
def test_order_history_does_not_override_policy_requests(history, query):
    router = RouterAgent()
    decision = router.route(query, history)
    assert decision.selected_tool == "policy_handler"
    assert not router.is_low_confidence(decision)


@pytest.mark.parametrize(
    "query",
    [
        "How do I change my account password?",
        "How do I contact customer support?",
        "What is your warranty policy?",
        "What are your business hours?",
    ],
)
def test_faq_does_not_reuse_a_prior_account(history, query):
    decision = RouterAgent().route(query, history)
    assert decision.selected_tool == "faq_search"
    assert decision.tool_input == {"query": query}


@pytest.mark.parametrize("query", ["humanity", "customs", "soundtrack", "waive hello"])
def test_substrings_are_not_support_requests(query):
    assert RouterAgent().route(query).selected_tool == "none"
