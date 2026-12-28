import json

import pytest

from src.tools.account_lookup import AccountLookupTool


@pytest.mark.parametrize("kind,value", [
    ("customer", "doe@example.com"), ("customer", "john.doe@"),
    ("customer", "cust00"), ("customer", "cust1"), ("customer", " "),
    ("order", "ORD0000"), ("order", "ORD000001extra"),
    ("order", "ORD1"), ("order", "1"), ("order", "other ORD000001"),
])
def test_partial_or_embedded_identifier_never_selects_a_record(kind, value):
    result = AccountLookupTool().run({"lookup_kind": kind, "identifier": value})
    assert not result["ok"] and result["data"] is None and not result["summary"]


@pytest.mark.parametrize("identifier", ["  JOHN.DOE@EXAMPLE.COM ", " cust001 ", "CUST #1"])
def test_customer_exact_match(identifier):
    out = AccountLookupTool().run({"lookup_kind": "customer", "identifier": identifier})
    assert out["data"]["customer_id"] == "CUST001"


@pytest.mark.parametrize("identifier", [" ord000001 ", "Ord #1"])
def test_order_exact_match(identifier):
    out = AccountLookupTool().run({"lookup_kind": "order", "identifier": identifier})
    assert out["data"]["order_id"] == "ORD000001"


def test_similar_emails_and_conflicting_keys(tmp_path):
    rows = [{"email": "john.doe@example.com", "customer_id": "CUST001"},
            {"email": "doe@example.com", "customer_id": "CUST002"},
            {"email": "DOE@example.com ", "customer_id": "CUST003"}]
    for records in (rows, rows[::-1]):
        (tmp_path / "customers.json").write_text(json.dumps(records))
        lookup = AccountLookupTool(tmp_path)
        out = lookup.run({"lookup_kind": "customer", "identifier": "doe@example.com"})
        assert out["failure"] == "ambiguous_identifier" and out["data"] is None
        out = lookup.run({"lookup_kind": "customer", "identifier": "john.doe@example.com"})
        assert out["data"]["customer_id"] == "CUST001"
    (tmp_path / "customers.json").write_text(json.dumps(rows[:2]))
    out = AccountLookupTool(tmp_path).run({"lookup_kind": "customer", "identifier": "doe@example.com"})
    assert out["data"]["customer_id"] == "CUST002"


@pytest.mark.parametrize("query,detail", [
    ("Can I send it back?", "30-day"),
    ("The wrong size arrived", "ticket"),
    ("Can you waive the restocking fee?", "No fee has been changed"),
    ("I want to sue the company", "ticket"),
])
def test_policy_intents_offer_actionable_guidance_without_acting(query, detail):
    from src.tools.policy_handler import PolicyHandlerTool
    out = PolicyHandlerTool().run({"query": query})
    assert detail in out["summary"]
    assert all(a["action"] == "policy_snippet" for a in out["actions"])
