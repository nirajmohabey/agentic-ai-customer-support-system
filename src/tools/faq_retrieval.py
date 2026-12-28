"""Deterministic FAQ retrieval from structured store (CSV keyword overlap). No LLM."""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import List, Tuple

import config
from src.tools.schemas import FAQInput, FAQOutput


class FAQRetrievalTool:
    """
    Single responsibility: match user text to FAQ rows via token overlap scoring.
    Failure cases: missing file, empty query, no match above minimum score.
    """

    MIN_SCORE = 0.12

    def __init__(self, data_dir: Path | None = None):
        self._data_dir = data_dir or config.DATA_DIR
        self._rows: List[Tuple[str, str, str]] = []
        self._row_tokens: List[set] = []
        self._load()

    def _load(self) -> None:
        path = self._data_dir / "faq.csv"
        if not path.exists():
            return
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                q = (row.get("question") or "").strip()
                a = (row.get("answer") or "").strip()
                c = (row.get("category") or "general").strip()
                if q and a:
                    self._rows.append((q, a, c))
                    self._row_tokens.append(self._tokens(q + " " + c))

    @staticmethod
    def _tokens(text: str) -> set:
        text = text[:2048].lower()
        text = re.sub(r"[^a-z0-9\s]", " ", text)
        return {t for t in text.split(maxsplit=128)[:128] if len(t) > 1}

    def run(self, inp: FAQInput) -> FAQOutput:
        q = (inp.get("query") or "").strip()
        if not q:
            return {
                "ok": False,
                "best_question": None,
                "best_answer": None,
                "score": 0.0,
                "failure": "empty_query",
            }
        if not self._rows:
            return {
                "ok": False,
                "best_question": None,
                "best_answer": None,
                "score": 0.0,
                "failure": "faq_store_missing_or_empty",
            }

        qt = self._tokens(q)
        if not qt:
            return {
                "ok": False,
                "best_question": None,
                "best_answer": None,
                "score": 0.0,
                "failure": "no_tokens",
            }

        best_score = 0.0
        best: Tuple[str, str, str] | None = None
        for idx, (question, answer, category) in enumerate(self._rows):
            t = self._row_tokens[idx]
            if not t:
                continue
            inter = len(qt & t)
            union = len(qt | t) or 1
            score = inter / union
            if score > best_score:
                best_score = score
                best = (question, answer, category)

        if best is None or best_score < self.MIN_SCORE:
            return {
                "ok": False,
                "best_question": best[0] if best else None,
                "best_answer": best[1] if best else None,
                "score": best_score,
                "failure": "no_confident_match",
            }

        return {
            "ok": True,
            "best_question": best[0],
            "best_answer": best[1],
            "score": best_score,
            "failure": None,
        }
