"""Minimal session memory: conversation turns and recent tool outputs."""
from __future__ import annotations

import json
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

    _context: Dict[str, Optional[str]] = field(default_factory=lambda: {
        "last_order_id": None, "last_customer_email": None, "last_customer_id": None,
    })

    @staticmethod
    def _remember(items, row, *, count=16, byte_limit=16384):
        row["ts"] = datetime.now().isoformat()
        items.append(row)
        del items[:-count]
        while items and len(json.dumps(items, ensure_ascii=False).encode()) > byte_limit:
            items.pop(0)

    def add_user(self, text: str) -> None:
        self._remember(self.messages, {"role": "user", "content": text[:1024]})

    def add_assistant(self, text: str, meta: Optional[Dict[str, Any]] = None) -> None:
        self._remember(self.messages, {"role": "assistant", "content": text[:2048], "meta": meta or {}})

    def record_tool_output(self, tool: str, payload: Dict[str, Any]) -> None:
        self._remember(self.tool_outputs, {"tool": tool, "payload": payload}, count=8)
        if not payload.get("ok"):
            return
        data = payload.get("data") or {}
        if payload.get("record_type") == "order" and data.get("order_id"):
            self._context["last_order_id"] = str(data["order_id"])[:64]
        if payload.get("record_type") == "customer":
            if data.get("email"):
                self._context["last_customer_email"] = str(data["email"]).lower()[:254]
            if data.get("customer_id"):
                self._context["last_customer_id"] = str(data["customer_id"])[:64]

    def append_trace(self, step: str, data: Dict[str, Any]) -> None:
        self._remember(self.traces, {"step": step, "data": data})

    def recent_turns(self, n: int = 8) -> List[Dict[str, Any]]:
        return self.messages[-n:]

    def get_routing_context(self) -> Dict[str, Optional[str]]:
        return self._context.copy()
