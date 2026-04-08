"""
Router Agent — deterministic intent classification and tool selection.
Explainable via matched rules stored in `explanation`.

Confidence hierarchy:
  * high  — pattern / entity (regex email, ORD######, CUST###, or session-resolved entity)
  * medium — keyword-bucket win with clear margin over runner-up
  * low   — unknown intent, or ambiguous (runner-up too close), or weak fallback
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional

import config
from src.tools.schemas import RouterToolName

if TYPE_CHECKING:
    from src.memory.store import SessionMemory


IntentName = Literal[
    "faq_general",
    "account_customer",
    "order_tracking",
    "policy_escalation",
    "unknown",
]

ConfidenceTier = Literal["high", "medium", "low"]


@dataclass
class RouterDecision:
    intent: IntentName
    confidence: float
    confidence_tier: ConfidenceTier
    selected_tool: RouterToolName
    tool_input: Dict[str, Any] = field(default_factory=dict)
    explanation: List[str] = field(default_factory=list)

    def to_trace_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent,
            "confidence": round(self.confidence, 4),
            "confidence_tier": self.confidence_tier,
            "selected_tool": self.selected_tool,
            "tool_input": self.tool_input,
            "explanation": list(self.explanation),
        }


class RouterAgent:
    """
    Rule-based router: keyword buckets + extracted entities + optional session context.
    """

    ORDER_KEYS = (
        "track",
        "tracking",
        "order status",
        "where is my order",
        "shipment",
        "shipped",
        "delivery",
        "package",
    )
    CUSTOMER_KEYS = (
        "my account",
        "account info",
        "profile",
        "customer id",
        "cust",
        "email on file",
        "lookup my account",
    )
    POLICY_KEYS = (
        "human",
        "agent",
        "representative",
        "complaint",
        "dispute",
        "refund",
        "warranty",
        "defective",
        "ticket",
        "escalate",
        "manager",
        "cancel my order",
        "chargeback",
    )
    FAQ_KEYS = (
        "return policy",
        "how long",
        "shipping time",
        "payment method",
        "do you ship",
        "international",
        "password",
        "faq",
        "what is your",
        "how do i",
    )

    _TIE_PRIORITY: Dict[IntentName, int] = {
        "policy_escalation": 0,
        "order_tracking": 1,
        "account_customer": 2,
        "faq_general": 3,
        "unknown": 99,
    }

    # Follow-up: no order id in text but user refers to prior order
    _ORDER_FOLLOWUP_PHRASES = (
        "that order",
        "this order",
        "same order",
        "the order",
        "tracking number",
        "where is it",
        "status of it",
        "delivered yet",
        "still waiting",
        "not arrived",
    )
    _CUSTOMER_FOLLOWUP_PHRASES = (
        "that account",
        "same account",
        "that email",
        "same customer",
        "lookup again",
        "those details",
    )

    def __init__(self, confidence_threshold: float | None = None):
        self._threshold = (
            confidence_threshold
            if confidence_threshold is not None
            else config.settings.confidence_threshold
        )

    @staticmethod
    def _extract_email(text: str) -> Optional[str]:
        m = re.search(
            r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
            text,
        )
        return m.group(0).lower() if m else None

    @staticmethod
    def _extract_order_id(text: str) -> Optional[str]:
        m = re.search(r"ORD\s*#?\s*(\d+)", text, re.I)
        if m:
            return "ORD" + m.group(1).zfill(6)
        m = re.search(r"ORD(\d+)", text, re.I)
        if m:
            return "ORD" + m.group(1).zfill(6)
        return None

    @staticmethod
    def _extract_customer_id(text: str) -> Optional[str]:
        m = re.search(r"CUST\s*#?\s*(\d+)", text, re.I)
        if m:
            return "CUST" + m.group(1).zfill(3)
        m = re.search(r"\bCUST(\d{3})\b", text, re.I)
        if m:
            return "CUST" + m.group(1)
        return None

    def _score_bucket(self, lower: str, keys: tuple) -> tuple[float, List[str]]:
        hits = [k for k in keys if k in lower]
        if not hits:
            return 0.0, []
        raw = min(1.0, 0.35 + 0.2 * len(hits))
        return raw, [f"matched:{h}" for h in hits[:5]]

    def _apply_memory_entities(
        self,
        q: str,
        lower: str,
        ctx: Dict[str, Optional[str]],
        explanation: List[str],
    ) -> tuple[Optional[str], Optional[str], Optional[str]]:
        """Fill missing email / order / cust from session when query is a follow-up."""
        email = self._extract_email(q)
        order_id = self._extract_order_id(q)
        cust_id = self._extract_customer_id(q)

        if order_id is None and ctx.get("last_order_id"):
            if any(p in lower for p in self._ORDER_FOLLOWUP_PHRASES) or (
                any(w in lower for w in ("tracking", "status", "delivered", "package"))
                and len(lower.split()) <= 14
            ):
                order_id = ctx["last_order_id"]
                explanation.append(f"context:last_order_id={order_id}")

        if email is None and cust_id is None and ctx.get("last_customer_email"):
            if any(p in lower for p in self._CUSTOMER_FOLLOWUP_PHRASES) or (
                "account" in lower and len(lower.split()) <= 10 and "@" not in q
            ):
                email = ctx["last_customer_email"]
                explanation.append("context:last_customer_email")

        if cust_id is None and ctx.get("last_customer_id") and email is None:
            if any(p in lower for p in self._CUSTOMER_FOLLOWUP_PHRASES):
                cust_id = ctx["last_customer_id"]
                explanation.append("context:last_customer_id")

        return email, order_id, cust_id

    def _tier_and_confidence(
        self,
        *,
        intent: IntentName,
        entity_for_winner: bool,
        keyword_score: float,
        runner_up: float,
        gap: float,
        explanation: List[str],
    ) -> tuple[ConfidenceTier, float]:
        """Map routing outcome to tier + numeric confidence (aligned with tier)."""
        if intent == "unknown":
            return "low", 0.24

        second = runner_up if runner_up > 0 else 0.0
        ambiguous = gap < 0.12 and second >= 0.32 and keyword_score > 0
        if ambiguous and not entity_for_winner:
            explanation.append("ambiguous:runner_up_close")
            return "low", 0.37

        if entity_for_winner:
            base = 0.9 + min(0.08, gap * 0.25)
            return "high", min(0.99, base)

        # Keyword-only win
        conf = min(0.76, max(0.52, 0.5 + (keyword_score - 0.35) * 0.45))
        return "medium", round(conf, 4)

    def route(
        self,
        query: str,
        memory: Optional["SessionMemory"] = None,
    ) -> RouterDecision:
        q = (query or "").strip()
        lower = q.lower()
        explanation: List[str] = []

        ctx: Dict[str, Optional[str]] = (
            memory.get_routing_context() if memory is not None else {}
        )
        email, order_id, cust_id = self._apply_memory_entities(
            q, lower, ctx, explanation
        )

        scores: Dict[IntentName, float] = {
            "faq_general": 0.0,
            "account_customer": 0.0,
            "order_tracking": 0.0,
            "policy_escalation": 0.0,
            "unknown": 0.0,
        }
        reasons: Dict[IntentName, List[str]] = {k: [] for k in scores}

        s, rs = self._score_bucket(lower, self.ORDER_KEYS)
        scores["order_tracking"] += s
        reasons["order_tracking"].extend(rs)

        s, rs = self._score_bucket(lower, self.CUSTOMER_KEYS)
        scores["account_customer"] += s
        reasons["account_customer"].extend(rs)

        s, rs = self._score_bucket(lower, self.POLICY_KEYS)
        scores["policy_escalation"] += s
        reasons["policy_escalation"].extend(rs)

        s, rs = self._score_bucket(lower, self.FAQ_KEYS)
        scores["faq_general"] += s
        reasons["faq_general"].extend(rs)

        if order_id:
            scores["order_tracking"] = max(scores["order_tracking"], 0.95)
            reasons["order_tracking"].append(f"entity:order_id={order_id}")
        if email:
            scores["account_customer"] = max(scores["account_customer"], 0.95)
            reasons["account_customer"].append(f"entity:email={email}")
        if cust_id:
            scores["account_customer"] = max(scores["account_customer"], 0.9)
            reasons["account_customer"].append(f"entity:customer_id={cust_id}")

        if scores["policy_escalation"] > 0 and any(
            w in lower for w in ("human", "agent", "refund", "complaint", "ticket")
        ):
            scores["policy_escalation"] += 0.15

        ranked = sorted(
            ((i, v) for i, v in scores.items() if i != "unknown"),
            key=lambda x: x[1],
            reverse=True,
        )
        best_intent: IntentName = "unknown"
        best_score = 0.0
        second_score = 0.0
        if ranked:
            top_val = ranked[0][1]
            if top_val <= 0:
                best_intent = "unknown"
                best_score = 0.0
                second_score = 0.0
            else:
                tied = [i for i, v in ranked if abs(v - top_val) < 1e-6]
                if len(tied) > 1:
                    best_intent = min(tied, key=lambda x: self._TIE_PRIORITY[x])
                    explanation.append(f"tie_break:priority_among_{len(tied)}")
                else:
                    best_intent = ranked[0][0]
                best_score = top_val
                rest = [v for i, v in ranked if i != best_intent]
                second_score = max(rest) if rest else 0.0

        gap = best_score - second_score

        if best_score == 0.0:
            best_intent = "unknown"
            best_score = 0.0
            explanation.append("no_keyword_bucket_matched")

        explanation.extend(reasons.get(best_intent, []))

        selected_tool: RouterToolName
        tool_input: Dict[str, Any] = {}

        if best_intent == "faq_general":
            selected_tool = "faq_search"
            tool_input = {"query": q}
        elif best_intent == "account_customer":
            selected_tool = "account_lookup"
            ident = email or cust_id or q
            tool_input = {"lookup_kind": "customer", "identifier": ident}
            explanation.append(f"tool_input.identifier={ident!r}")
        elif best_intent == "order_tracking":
            selected_tool = "account_lookup"
            ident = order_id or q
            tool_input = {"lookup_kind": "order", "identifier": ident}
            explanation.append(f"tool_input.identifier={ident!r}")
        elif best_intent == "policy_escalation":
            selected_tool = "policy_handler"
            tool_input = {"query": q}
        else:
            selected_tool = "none"
            tool_input = {}

        if best_intent == "unknown":
            selected_tool = "none"
            tool_input = {}

        entity_for_winner = False
        if best_intent == "order_tracking" and order_id:
            entity_for_winner = True
        elif best_intent == "account_customer" and (email or cust_id):
            entity_for_winner = True

        tier, confidence = self._tier_and_confidence(
            intent=best_intent,
            entity_for_winner=entity_for_winner,
            keyword_score=scores[best_intent] if best_intent != "unknown" else 0.0,
            runner_up=second_score,
            gap=gap,
            explanation=explanation,
        )

        return RouterDecision(
            intent=best_intent,
            confidence=confidence,
            confidence_tier=tier,
            selected_tool=selected_tool,
            tool_input=tool_input,
            explanation=explanation,
        )

    def is_low_confidence(self, decision: RouterDecision) -> bool:
        if decision.confidence_tier == "low":
            return True
        return decision.confidence < self._threshold
