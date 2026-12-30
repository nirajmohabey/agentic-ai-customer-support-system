"""Deterministic customer and order lookup against mock JSON stores."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import config
from src.tools.schemas import AccountLookupInput, AccountLookupOutput


class AccountLookupTool:
    """
    Single responsibility: resolve customer by email/id or order by order id.
    Failure cases: missing DB files, unknown id, ambiguous input for kind.
    """

    def __init__(self, data_dir: Path | None = None):
        self._data_dir = data_dir or config.DATA_DIR
        self._customers: List[Dict[str, Any]] = self._read_json("customers.json")
        self._orders: List[Dict[str, Any]] = self._read_json("orders.json")
        self._customer_exact = self._index(self._customers, ("email", "customer_id"))
        self._order_exact = self._index(self._orders, ("order_id",))

    @staticmethod
    def _index(rows, fields):
        index = {}
        for row in rows:
            keys = {str(row.get(field) or "").strip().lower() for field in fields}
            for key in keys - {""}:
                # Collisions must never depend on JSON row order.
                index[key] = None if key in index else row
        return index

    def _read_json(self, name: str) -> List[Dict[str, Any]]:
        path = self._data_dir / name
        if not path.exists():
            return []
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []

    @staticmethod
    def _key(kind: str, identifier: str) -> str:
        key = identifier.lower().strip()
        prefix, width = ("ord", 6) if kind == "order" else ("cust", 3)
        short = re.fullmatch(rf"{prefix}\s*#\s*([0-9]{{1,{width}}})", key)
        return prefix + short[1].zfill(width) if short else key

    @staticmethod
    def _owned(row: Dict[str, Any], owner: Optional[str]) -> bool:
        """An owner sees only their own rows. No owner means a local, single-operator run."""
        return owner is None or str(row.get("customer_id") or "").strip().lower() == owner.strip().lower()

    @staticmethod
    def _not_found(kind: str) -> AccountLookupOutput:
        # The same answer as an unknown ID, so callers cannot tell that the record exists.
        return {
            "ok": False,
            "record_type": kind,
            "data": None,
            "summary": "",
            "failure": f"{kind}_not_found",
        }

    def run(self, inp: AccountLookupInput) -> AccountLookupOutput:
        kind = inp.get("lookup_kind")
        ident = (inp.get("identifier") or "").strip()
        owner = inp.get("customer_id")
        if not ident:
            return {
                "ok": False,
                "record_type": None,
                "data": None,
                "summary": "",
                "failure": "missing_identifier",
            }
        key = self._key(kind, ident)
        if kind == "customer":
            if not self._customers:
                return {
                    "ok": False,
                    "record_type": "customer",
                    "data": None,
                    "summary": "",
                    "failure": "customer_db_unavailable",
                }
            c = self._customer_exact.get(key)
            if c and not self._owned(c, owner):
                return self._not_found("customer")
            if not c:
                return {
                    "ok": False,
                    "record_type": "customer",
                    "data": None,
                    "summary": "",
                    "failure": "ambiguous_identifier" if key in self._customer_exact else "customer_not_found",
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
            o = self._order_exact.get(key)
            if o and not self._owned(o, owner):
                return self._not_found("order")
            if not o:
                return {
                    "ok": False,
                    "record_type": "order",
                    "data": None,
                    "summary": "",
                    "failure": "ambiguous_identifier" if key in self._order_exact else "order_not_found",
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
