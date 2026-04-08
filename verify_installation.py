"""Verify core imports and data files for the decision system."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    ok = True
    checks = [
        ("src.orchestration.pipeline", "from src.orchestration.pipeline import SupportOrchestrator"),
        ("src.agents.router_agent", "from src.agents.router_agent import RouterAgent"),
        ("src.tools.faq_retrieval", "from src.tools.faq_retrieval import FAQRetrievalTool"),
        ("api", "import api"),
    ]
    for name, stmt in checks:
        try:
            exec(stmt)
            print(f"[OK] {name}")
        except Exception as e:
            print(f"[FAIL] {name}: {e}")
            ok = False

    for rel in ("data/faq.csv", "data/customers.json", "data/orders.json"):
        p = ROOT / rel
        if p.exists():
            print(f"[OK] {rel}")
        else:
            print(f"[MISSING] {rel}")
            ok = False

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
