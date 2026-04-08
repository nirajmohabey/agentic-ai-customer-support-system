#!/usr/bin/env python3
"""
CLI entrypoint for the decision system (primary interface — not chat UX).
Usage: python run_system.py "your query here"
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.memory.store import SessionMemory
from src.orchestration.pipeline import SupportOrchestrator


def main() -> None:
    q = " ".join(sys.argv[1:]).strip() or "What is your return policy?"
    orch = SupportOrchestrator()
    mem = SessionMemory()
    result = orch.run(q, mem)
    print(result.response)
    print()
    print("--- structured trace ---")
    print(json.dumps(result.trace, indent=2, default=str))
    print()
    print("--- one-line trace ---")
    print(result.trace_line())


if __name__ == "__main__":
    main()
