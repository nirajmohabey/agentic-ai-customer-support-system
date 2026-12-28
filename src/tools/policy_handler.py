"""Informational policy snippets and escalation guidance."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List

from src.tools.schemas import PolicyInput, PolicyOutput


_TOPICS = {
    "returns": r"(?:send|mail|ship)\s+(?:\w+\s+){0,4}back",
    "legal": r"legal action|sue|lawsuit|suing",
    "mismatch": r"(?:wrong|incorrect)\s+(?:colou?r|size|item|product)",
    "fees": r"restocking fees?|fee waiver|waive\s+(?:\w+\s+){0,3}(?:fees?|charges?)",
}


def policy_topic(text: str) -> str | None:
    """Recognize requests shared by the router and the policy tool."""
    for name, pattern in _TOPICS.items():
        if re.search(rf"\b(?:{pattern})\b", text, re.I):
            return name
    return None


# Static policy text (deterministic).
POLICY_SNIPPETS: List[tuple[tuple[str, ...], str]] = [
    (
        ("return", "refund", "returns", "exchange"),
        "Returns: 30-day window, unused items in original packaging. Open a ticket for "
        "return labels; refunds post within 5-7 business days after warehouse receipt.",
    ),
    (
        ("warranty", "defect", "broken", "not working"),
        "Warranty: 1-year manufacturing defects coverage. For urgent safety issues, "
        "request human escalation; you can submit a ticket for specialist review.",
    ),
    (
        ("cancel", "cancellation"),
        "Cancellations: allowed within 24 hours if the order has not shipped. "
        "Use order lookup for status; if shipped, standard return policy applies.",
    ),
    (
        ("human", "agent", "person", "representative", "manager"),
        "Escalation: submit a ticket to request a human agent.",
    ),
    (
        ("mismatch",),
        "For an item that differs from your order, submit a ticket with the order number and item details.",
    ),
    (
        ("fees",),
        "Support can review a fee waiver request. Submit a ticket with the order number. No fee has been changed.",
    ),
    (
        ("ticket", "complaint", "dispute", "legal"),
        "Ticketing: submit a ticket separately to request support.",
    ),
]


class PolicyHandlerTool:
    """Informational only. Ticket submission requires explicit confirmation."""

    def __init__(self, data_dir: Path | None = None):
        self._data_dir = data_dir

    def run(self, inp: PolicyInput) -> PolicyOutput:
        query = (inp.get("query") or inp.get("reason") or "").strip()
        if not query:
            return {"ok": False, "actions": [], "summary": "", "failure": "empty_query"}

        actions: List[Dict[str, Any]] = []
        lower = query.lower()
        topic = policy_topic(query)

        def matches(keywords):
            return any(re.search(rf"\b{re.escape(k)}\b", lower) for k in keywords)

        for keywords, snippet in POLICY_SNIPPETS:
            if topic in keywords or matches(keywords):
                actions.append({"action": "policy_snippet", "detail": snippet})

        wants_human = matches(
            ("human", "agent", "person", "representative", "manager")
        )
        if wants_human:
            actions.append(
                {
                    "action": "escalation",
                    "detail": "Human support requested. Submit a ticket to join the queue.",
                }
            )

        if not actions:
            actions.append(
                {
                    "action": "clarification",
                    "detail": "No specific policy matched. Please state order id, email, or "
                    "whether you need returns, billing, or technical help.",
                }
            )

        parts = [a["detail"] for a in actions]
        summary = " ".join(parts)
        return {"ok": True, "actions": actions, "summary": summary, "failure": None}
