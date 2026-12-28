"""
Response Agent — combines tool outputs into a single consistent customer-facing text.
Deterministic templates only (no LLM).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


class ResponseAgent:
    def compose(
        self,
        *,
        query: str,
        decision_summary: Dict[str, Any],
        tool_name: Optional[str],
        tool_output: Optional[Dict[str, Any]],
        fallback_reason: Optional[str] = None,
    ) -> str:
        lines: List[str] = []

        if fallback_reason == "low_confidence_router":
            lines.append(
                "[Clarification needed] The system could not route your request with "
                "high confidence. Please provide an order number (e.g. ORD000001), the "
                "email on your account, or say if you need policy, billing, or returns help."
            )
            return "\n".join(lines)

        if fallback_reason == "no_tool":
            lines.append(
                "[Clarification needed] Rephrase with an order id, account email, or a "
                "specific policy question."
            )
            return "\n".join(lines)

        if tool_name == "faq_search" and tool_output:
            if tool_output.get("ok"):
                lines.append("**Answer (from FAQ)**")
                lines.append(f"Q: {tool_output.get('best_question')}")
                lines.append(f"A: {tool_output.get('best_answer')}")
                lines.append(f"(match score: {tool_output.get('score', 0):.2f})")
            else:
                lines.append(
                    f"[FAQ] No confident match ({tool_output.get('failure')}). "
                    "Try different wording or contact support with order/email details."
                )
            return "\n".join(lines)

        if tool_name == "account_lookup" and tool_output:
            if tool_output.get("ok"):
                lines.append("**Account / order lookup**")
                lines.append(tool_output.get("summary") or "")
            else:
                lines.append(
                    f"[Lookup failed: {tool_output.get('failure')}] "
                    "Please provide one complete account email, customer ID, or order number."
                )
            return "\n".join(lines)

        if tool_name == "policy_handler" and tool_output:
            if tool_output.get("ok"):
                lines.append("**Policy / escalation**")
                for act in tool_output.get("actions") or []:
                    a = act.get("action")
                    d = act.get("detail", "")
                    if a == "ticket_created" and act.get("ticket_id"):
                        lines.append(f"- Ticket {act['ticket_id']}: {d}")
                    else:
                        lines.append(f"- {d}")
            else:
                lines.append(
                    f"[Policy handler error: {tool_output.get('failure')}] "
                    "Please retry or ask for a human agent."
                )
            return "\n".join(lines)

        lines.append("[System] No tool output to format.")
        return "\n".join(lines)
