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
from src.tools.policy_handler import policy_topic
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
        "order number",
        "order id",
        "that order",
        "this order",
        "where is my order",
        "shipment",
        "shipped",
        "delivery",
        "package",
    )
    CUSTOMER_KEYS = (
        "account",
        "accounts",
        "account info",
        "profile",
        "customer id",
        "customer number",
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
        "damaged",
        "broken",
    )
    FAQ_KEYS = (
        "return policy",
        "exchange policy",
        "warranty policy",
        "billing address",
        "create an account",
        "customer support",
        "business hours",
        "bulk orders",
        "promo code",
        "gift cards",
        "how long",
        "shipping time",
        "payment method",
        "payment methods",
        "do you ship",
        "international",
        "password",
        "faq",
        "what is your",
        "how do i",
        "how can i",
        "how can i track",
        "how do i track",
        "can i change",
        "what happens if",
    )

    _TIE_PRIORITY: Dict[IntentName, int] = {
        "policy_escalation": 0,
        "order_tracking": 1,
        "account_customer": 2,
        "faq_general": 3,
        "unknown": 99,
    }

    # Reuse a prior successful lookup only on a clear reference to that record.
    _ORDER_FOLLOWUP = re.compile(
        r"(?:where is |show |track |status of |what is the status of )?"
        r"(?:that order|this order|the same order)(?: now| again)?"
        r"|(?:where is|status of) it(?: now)?|(?:has it been )?delivered yet"
        r"|still waiting(?: (?:on|for) (?:that|the|my|this) "
        r"(?:order|delivery|shipment|package|parcel|thing)(?: from [a-z ]+)?)?"
        r"|tracking number|not arrived"
    )
    _CUSTOMER_FOLLOWUP = re.compile(
        r"(?:show |look up |check )?(?:the )?(?:same|that) (?:account|email|customer)"
        r"|look ?up again|those details"
    )
    _EMAIL = re.compile(
        r"[a-z0-9][a-z0-9_%+-]*(?:\.[a-z0-9_%+-]+)*@"
        r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}",
        re.ASCII,
    )

    def __init__(self, confidence_threshold: float | None = None):
        self._threshold = (
            confidence_threshold
            if confidence_threshold is not None
            else config.settings.confidence_threshold
        )

    @classmethod
    def _identifiers(cls, lower: str) -> set[tuple[IntentName, str]]:
        """Keep whole tokens. An invalid candidate blocks fallback to session data."""
        candidates: set[tuple[IntentName, str]] = set()
        text = re.sub(r"\b(ord|cust)\s*#\s*", r"\1#", lower)
        for word in text.split():
            token = word.strip('()[]<>"').rstrip(".,!?;:").strip('()[]<>"')
            if "@" in token:
                email = token if cls._EMAIL.fullmatch(token) else ""
                candidates.add(("account_customer", email))
                continue
            match = re.search(r"(ord|cust)(?=[#0-9])", token)
            if not match and token not in {"ord", "cust"}:
                continue
            prefix = match[1] if match else token
            kind: IntentName = "order_tracking" if prefix == "ord" else "account_customer"
            width = 6 if prefix == "ord" else 3
            short = re.fullmatch(rf"{prefix}#([0-9]{{1,{width}}})", token)
            if short:
                token = prefix + short[1].zfill(width)
            valid = re.fullmatch(rf"{prefix}[0-9]{{{width}}}", token)
            candidates.add((kind, token.upper() if valid else ""))
        return candidates

    def _score_bucket(self, lower: str, keys: tuple) -> tuple[float, List[str]]:
        hits = [k for k in keys if re.search(rf"\b{re.escape(k)}\b", lower)]
        if not hits:
            return 0.0, []
        raw = min(1.0, 0.35 + 0.2 * len(hits))
        return raw, [f"matched:{h}" for h in hits[:5]]

    def _apply_memory_entities(
        self,
        lower: str,
        ctx: Dict[str, Optional[str]],
        explanation: List[str],
    ) -> tuple[Optional[IntentName], str]:
        candidates = self._identifiers(lower)
        if len(candidates) == 1:
            return candidates.pop()
        if candidates:
            explanation.append("multiple_identifiers")
            kind = "order_tracking" if any(k == "order_tracking" for k, _ in candidates) else "account_customer"
            return kind, ""
        phrase = lower.rstrip(".!?")
        if self._ORDER_FOLLOWUP.fullmatch(phrase) and ctx.get("last_order_id"):
            explanation.append(f"context:last_order_id={ctx['last_order_id']}")
            return "order_tracking", ctx["last_order_id"] or ""
        if self._CUSTOMER_FOLLOWUP.fullmatch(phrase):
            for key in ("last_customer_email", "last_customer_id"):
                if ctx.get(key):
                    explanation.append(f"context:{key}")
                    return "account_customer", ctx[key] or ""
        return None, ""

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
        lookup_intent, identifier = self._apply_memory_entities(lower, ctx, explanation)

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

        topic = policy_topic(lower)
        if topic:
            scores["policy_escalation"] = max(scores["policy_escalation"], 0.9)
            reasons["policy_escalation"].append(f"policy:{topic}")

        if lookup_intent:
            scores[lookup_intent] = max(scores[lookup_intent], 0.95)
            if identifier:
                entity = "order_id" if lookup_intent == "order_tracking" else (
                    "email" if "@" in identifier else "customer_id"
                )
                reasons[lookup_intent].append(f"entity:{entity}={identifier}")
            else:
                reasons[lookup_intent].append("needs_complete_identifier")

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
        elif best_intent in ("account_customer", "order_tracking"):
            selected_tool = "account_lookup"
            kind = "order" if best_intent == "order_tracking" else "customer"
            ident = identifier if best_intent == lookup_intent else ""
            tool_input = {"lookup_kind": kind, "identifier": ident}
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

        tier, confidence = self._tier_and_confidence(
            intent=best_intent,
            entity_for_winner=bool(identifier and best_intent == lookup_intent),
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
