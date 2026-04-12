"""Deterministic customer and order lookup against mock JSON stores."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import config
from src.tools.schemas import AccountLookupInput


class AccountLookupTool:
    """
    Single responsibility: resolve customer by email/id or order by order id.
    Failure cases: missing DB files, unknown id, ambiguous input for kind.
    """

    def __init__(self, data_dir: Path | None = None):
        self._data_dir = data_dir or config.DATA_DIR
        self._customers: List[Dict[str, Any]] = self._read_json("customers.json")
        self._orders: List[Dict[str, Any]] = self._read_json("orders.json")
        self._customer_exact: Dict[str, Dict[str, Any]] = {}
        self._order_exact: Dict[str, Dict[str, Any]] = {}
        self._build_indexes()

    def _build_indexes(self) -> None:
        for c in self._customers:
            email = str(c.get("email", "")).lower().strip()
            cid = str(c.get("customer_id", "")).lower().strip()
            if email:
                self._customer_exact[email] = c
            if cid:
                self._customer_exact[cid] = c
        for o in self._orders:
            oid = str(o.get("order_id", "")).upper().strip()
            if oid:
                self._order_exact[oid] = o

    def _read_json(self, name: str) -> List[Dict[str, Any]]:
        path = self._data_dir / name
        if not path.exists():
            return []
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []

    @staticmethod
    def _normalize_order_id(raw: str) -> str:
        s = raw.upper().strip()
        m = re.search(r"ORD\s*#?\s*(\d+)", s, re.I)
        if m:
            return "ORD" + m.group(1).zfill(6)
        m = re.search(r"ORD(\d+)", s, re.I)
        if m:
            return "ORD" + m.group(1).zfill(6)
        if s.isdigit():
            return "ORD" + s.zfill(6)
        return s

    def _find_customer(self, identifier: str) -> Optional[Dict[str, Any]]:
        ident = identifier.lower().strip()
        exact = self._customer_exact.get(ident)
        if exact:
            return exact
        for c in self._customers:
            email = str(c.get("email", "")).lower()
            cid = str(c.get("customer_id", "")).lower()
            if ident in email or ident in cid:
                return c
        return None

    def _find_order(self, identifier: str) -> Optional[Dict[str, Any]]:
        oid = self._normalize_order_id(identifier)
        exact = self._order_exact.get(oid)
        if exact:
            return exact
        for o in self._orders:
            if oid and oid in str(o.get("order_id", "")).upper():
                return o
        return None

    def run(self, inp: AccountLookupInput) -> AccountLookupOutput:
        kind = inp.get("lookup_kind")
        ident = (inp.get("identifier") or "").strip()
        if not ident:
            return {
                "ok": False,
                "record_type": None,
                "data": None,
                "summary": "",
                "failure": "missing_identifier",
            }
        if kind == "customer":
            if not self._customers:
                return {
                    "ok": False,
                    "record_type": "customer",
                    "data": None,
                    "summary": "",
                    "failure": "customer_db_unavailable",
                }
            c = self._find_customer(ident)
            if not c:
                return {
                    "ok": False,
                    "record_type": "customer",
                    "data": None,
                    "summary": "",
                    "failure": "customer_not_found",
                }
            summary = (
                f"Customer {c.get('name')} ({c.get('customer_id')}), "
                f"tier {c.get('account_tier')}, status {c.get('status')}."
            )
            return {
                "ok": True,
                "record_type": "customer",
                "data": dict(c),
                "summary": summary,
                "failure": None,
            }

        if kind == "order":
            if not self._orders:
                return {
                    "ok": False,
                    "record_type": "order",
                    "data": None,
                    "summary": "",
                    "failure": "order_db_unavailable",
                }
            o = self._find_order(ident)
            if not o:
                return {
                    "ok": False,
                    "record_type": "order",
                    "data": None,
                    "summary": "",
                    "failure": "order_not_found",
                }
            summary = (
                f"Order {o.get('order_id')} is {o.get('status')} "
                f"(payment {o.get('payment_status')})."
            )
            return {
                "ok": True,
                "record_type": "order",
                "data": dict(o),
                "summary": summary,
                "failure": None,
            }

        return {
            "ok": False,
            "record_type": None,
            "data": None,
            "summary": "",
            "failure": "invalid_lookup_kind",
        }
