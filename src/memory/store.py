"""Minimal session memory: conversation turns and recent tool outputs."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass
class SessionMemory:
    session_id: Optional[str] = None
    customer_id: Optional[str] = None
    messages: List[Dict[str, Any]] = field(default_factory=list)
    tool_outputs: List[Dict[str, Any]] = field(default_factory=list)
    traces: List[Dict[str, Any]] = field(default_factory=list)

    def add_user(self, text: str) -> None:
        self.messages.append(
            {
                "role": "user",
                "content": text,
                "ts": datetime.now().isoformat(),
            }
        )

    def add_assistant(self, text: str, meta: Optional[Dict[str, Any]] = None) -> None:
        self.messages.append(
            {
                "role": "assistant",
                "content": text,
                "ts": datetime.now().isoformat(),
                "meta": meta or {},
            }
        )

    def record_tool_output(self, tool: str, payload: Dict[str, Any]) -> None:
        self.tool_outputs.append(
            {
                "tool": tool,
                "payload": payload,
                "ts": datetime.now().isoformat(),
            }
        )

    def append_trace(self, step: str, data: Dict[str, Any]) -> None:
        self.traces.append({"step": step, "data": data, "ts": datetime.now().isoformat()})

    def recent_turns(self, n: int = 8) -> List[Dict[str, Any]]:
        return self.messages[-n:]

    def get_routing_context(self) -> Dict[str, Optional[str]]:
        """
        Summarize last successful lookups for follow-up routing.
        Scans recent tool_outputs newest-first.
        """
        last_order: Optional[str] = None
        last_email: Optional[str] = None
        last_cust: Optional[str] = None
        for entry in reversed(self.tool_outputs):
            payload = entry.get("payload") or {}
            if not payload.get("ok"):
                continue
            data = payload.get("data") or {}
            rt = payload.get("record_type")
            if rt == "order" and data.get("order_id") and last_order is None:
                last_order = str(data["order_id"])
            if rt == "customer":
                if data.get("email") and last_email is None:
                    last_email = str(data["email"]).lower()
                if data.get("customer_id") and last_cust is None:
                    last_cust = str(data["customer_id"])
            if last_order and last_email:
                break
        return {
            "last_order_id": last_order,
            "last_customer_email": last_email,
            "last_customer_id": last_cust,
        }
