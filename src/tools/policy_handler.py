"""Informational policy snippets and escalation guidance."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from src.tools.schemas import PolicyInput, PolicyOutput


# Static policy text (deterministic).
POLICY_SNIPPETS: List[tuple[tuple[str, ...], str]] = [
    (
        ("return", "refund", "send back", "exchange"),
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

        for keywords, snippet in POLICY_SNIPPETS:
            if any(k in lower for k in keywords):
                actions.append({"action": "policy_snippet", "detail": snippet})

        wants_human = any(
            k in lower for k in ("human", "agent", "person", "representative", "manager")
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
