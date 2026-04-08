"""Tests for deterministic tools and router."""
import pytest

from src.agents.router_agent import RouterAgent
from src.tools.account_lookup import AccountLookupTool
from src.tools.faq_retrieval import FAQRetrievalTool
from src.tools.policy_handler import PolicyHandlerTool


class TestRouter:
    def test_route_faq(self):
        r = RouterAgent().route("What is your return policy?")
        assert r.intent == "faq_general"
        assert r.selected_tool == "faq_search"

    def test_route_order(self):
        r = RouterAgent().route("Track ORD000001")
        assert r.intent == "order_tracking"
        assert r.selected_tool == "account_lookup"
        assert r.tool_input.get("lookup_kind") == "order"

    def test_route_unknown(self):
        r = RouterAgent().route("asdf qwerty zzz")
        assert r.intent == "unknown"
        assert r.selected_tool == "none"
        assert r.confidence_tier == "low"

    def test_route_order_high_tier(self):
        r = RouterAgent().route("Track ORD000001")
        assert r.confidence_tier == "high"
        assert r.confidence >= 0.85

    def test_follow_up_resolves_order_from_memory(self):
        from src.memory.store import SessionMemory

        mem = SessionMemory()
        mem.record_tool_output(
            "account_lookup",
            {
                "ok": True,
                "record_type": "order",
                "data": {"order_id": "ORD000003"},
                "summary": "",
                "failure": None,
            },
        )
        r = RouterAgent().route("Where is that order now?", mem)
        assert r.tool_input.get("identifier") == "ORD000003"
        assert r.confidence_tier == "high"
        assert any(x.startswith("context:") for x in r.explanation)


class TestFAQTool:
    def test_faq_hit(self):
        tool = FAQRetrievalTool()
        out = tool.run({"query": "What is your return policy?"})
        assert out.get("ok") is True
        assert "return" in (out.get("best_answer") or "").lower()


class TestAccountTool:
    def test_customer(self):
        tool = AccountLookupTool()
        out = tool.run({"lookup_kind": "customer", "identifier": "john.doe@example.com"})
        assert out.get("ok") is True
        assert out.get("record_type") == "customer"

    def test_order(self):
        tool = AccountLookupTool()
        out = tool.run({"lookup_kind": "order", "identifier": "ORD000001"})
        assert out.get("ok") is True


class TestPolicyTool:
    def test_human_path(self):
        tool = PolicyHandlerTool()
        out = tool.run({"query": "I need a human agent"})
        assert out.get("ok") is True
        actions = out.get("actions") or []
        assert any(a.get("action") == "escalation" for a in actions)
