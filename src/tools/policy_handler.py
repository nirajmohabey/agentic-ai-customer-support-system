"""Rule-based policy snippets, ticket creation, and escalation — no LLM."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import config
from src.tools.schemas import PolicyInput

# Serialize ticket persistence (same path across tool instances / threads).
_TICKET_WRITE_LOCK = threading.Lock()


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
        "request human escalation; otherwise a ticket is created for specialist review.",
    ),
    (
        ("cancel", "cancellation"),
        "Cancellations: allowed within 24 hours if the order has not shipped. "
        "Use order lookup for status; if shipped, standard return policy applies.",
    ),
    (
        ("human", "agent", "person", "representative", "manager"),
        "Escalation: transferring to a human agent per your request.",
    ),
    (
        ("ticket", "complaint", "dispute", "legal"),
        "Ticketing: a support ticket will be recorded with priority based on keywords.",
    ),
]


class PolicyHandlerTool:
    """
    Single responsibility: apply keyword policies, create tickets, emit escalation path.
    Failure cases: ticket file not writable (handled gracefully).
    """

    def __init__(self, data_dir: Path | None = None):
        self._data_dir = data_dir or config.DATA_DIR
        self._tickets_path = self._data_dir / "tickets.json"

    def _save_ticket(self, row: Dict[str, Any]) -> str:
        with _TICKET_WRITE_LOCK:
            tickets: List[Dict[str, Any]] = []
            if self._tickets_path.exists():
                try:
                    with self._tickets_path.open(encoding="utf-8") as f:
                        raw = json.load(f)
                    if isinstance(raw, list):
                        tickets = raw
                except (OSError, json.JSONDecodeError):
                    tickets = []
            ticket_id = f"TKT-{uuid.uuid4().hex[:8].upper()}"
            row = {
                "ticket_id": ticket_id,
                "created_at": datetime.now().isoformat(),
                **row,
            }
            tickets.append(row)
            self._tickets_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(
                suffix=".tmp",
                prefix="tickets_",
                dir=str(self._tickets_path.parent.resolve()),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(tickets, f, indent=2)
                os.replace(tmp_path, self._tickets_path)
            except Exception:
                try:
                    if os.path.isfile(tmp_path):
                        os.unlink(tmp_path)
                except OSError:
                    pass
                raise
            return ticket_id

    @staticmethod
    def _priority(text: str) -> str:
        t = text.lower()
        if any(k in t for k in ("urgent", "critical", "legal", "charge", "fraud")):
            return "high"
        if any(k in t for k in ("delay", "slow", "wrong")):
            return "medium"
        return "normal"

    @staticmethod
    def _category(text: str) -> str:
        t = text.lower()
        if any(k in t for k in ("bill", "payment", "refund", "charge")):
            return "billing"
        if any(k in t for k in ("ship", "deliver", "track", "package")):
            return "shipping"
        if any(k in t for k in ("account", "password", "login")):
            return "account"
        return "general"

    def run(self, inp: PolicyInput) -> PolicyOutput:
        query = (inp.get("query") or inp.get("reason") or "").strip()
        if not query:
            return {"ok": False, "actions": [], "summary": "", "failure": "empty_query"}

        actions: List[Dict[str, Any]] = []
        lower = query.lower()

        matched_snippet = False
        for keywords, snippet in POLICY_SNIPPETS:
            if any(k in lower for k in keywords):
                actions.append({"action": "policy_snippet", "detail": snippet})
                matched_snippet = True

        wants_human = any(
            k in lower for k in ("human", "agent", "person", "representative", "manager")
        )
        wants_ticket = any(
            k in lower for k in ("ticket", "complaint", "dispute", "issue", "problem")
        ) or bool(re.search(r"\bdefective\b|\bbroken\b", lower))

        ticket_id: str | None = None
        if wants_ticket or wants_human:
            try:
                ticket_id = self._save_ticket(
                    {
                        "status": "open",
                        "priority": self._priority(query),
                        "category": self._category(query),
                        "description": query[:2000],
                        "customer_id": "UNKNOWN",
                    }
                )
                actions.append(
                    {
                        "action": "ticket_created",
                        "detail": "Support ticket opened for specialist review.",
                        "ticket_id": ticket_id,
                    }
                )
            except OSError:
                return {
                    "ok": False,
                    "actions": actions,
                    "summary": "",
                    "failure": "ticket_persist_error",
                }

        if wants_human:
            actions.append(
                {
                    "action": "escalation",
                    "detail": "Queued for human support; reference any ticket id above.",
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
