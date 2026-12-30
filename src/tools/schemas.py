"""Strict input/output shapes for tools (documentation + runtime validation)."""
from typing import Any, Dict, List, Literal, Optional, TypedDict, Union


class FAQInput(TypedDict):
    """Input for FAQ retrieval."""

    query: str


class FAQOutput(TypedDict):
    """Output from FAQ retrieval."""

    ok: bool
    best_question: Optional[str]
    best_answer: Optional[str]
    score: float
    failure: Optional[str]


class AccountLookupInput(TypedDict, total=False):
    """Input for account / order lookup."""

    lookup_kind: Literal["customer", "order"]
    identifier: str
    customer_id: Optional[str]  # Signed-in customer. Other customers' rows read as not found.


class AccountLookupOutput(TypedDict):
    """Output from account lookup."""

    ok: bool
    record_type: Optional[str]
    data: Optional[Dict[str, Any]]
    summary: str
    failure: Optional[str]


class PolicyAction(TypedDict, total=False):
    """Structured policy handler action."""

    action: Literal["policy_snippet", "ticket_created", "escalation", "clarification"]
    detail: str
    ticket_id: Optional[str]


class PolicyInput(TypedDict, total=False):
    """Input for policy / escalation handler."""

    query: str
    reason: str
    context_from_router: str


class PolicyOutput(TypedDict):
    """Output from policy handler."""

    ok: bool
    actions: List[PolicyAction]
    summary: str
    failure: Optional[str]


RouterToolName = Literal["faq_search", "account_lookup", "policy_handler", "none"]
