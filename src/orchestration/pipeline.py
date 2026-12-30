"""
Explicit pipeline (no hidden calls):
User Query → Router → Tool execution → Memory update → Response Agent
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import config
from src.agents.response_agent import ResponseAgent
from src.agents.router_agent import RouterAgent
from src.memory.store import SessionMemory
from src.tools.account_lookup import AccountLookupTool
from src.tools.faq_retrieval import FAQRetrievalTool
from src.tools.policy_handler import PolicyHandlerTool


@dataclass
class PipelineResult:
    response: str
    trace: Dict[str, Any]
    latency_s: float
    memory: SessionMemory

    def trace_line(self) -> str:
        t = self.trace
        q = t.get("query", "")
        intent = t.get("router", {}).get("intent")
        tool = t.get("executed_tool") or t.get("router", {}).get("selected_tool")
        summary = (t.get("tool_output") or {}).get("summary") or (
            t.get("tool_output") or {}
        ).get("best_answer")
        if summary and len(str(summary)) > 120:
            summary = str(summary)[:117] + "..."
        resp = self.response.replace("\n", " ")[:160]
        return (
            f"Query -> intent={intent} -> tool={tool} -> result={summary!r} -> response={resp!r}"
        )


class SupportOrchestrator:
    def __init__(self) -> None:
        self.router = RouterAgent()
        self.response_agent = ResponseAgent()
        self.tools = {
            "faq_search": FAQRetrievalTool(),
            "account_lookup": AccountLookupTool(),
            "policy_handler": PolicyHandlerTool(),
        }

    def _execute_tool(
        self, name: str, tool_input: Dict[str, Any], customer_id: Optional[str] = None
    ) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        if name not in self.tools:
            return None, "unknown_tool"
        try:
            if name == "faq_search":
                out = self.tools[name].run({"query": tool_input.get("query", "")})
            elif name == "account_lookup":
                out = self.tools[name].run(
                    {
                        "lookup_kind": tool_input.get("lookup_kind", "customer"),
                        "identifier": tool_input.get("identifier", ""),
                        "customer_id": customer_id,
                    }
                )
            elif name == "policy_handler":
                out = self.tools[name].run({"query": tool_input.get("query", "")})
            else:
                return None, "unhandled_tool"
            return out, None
        except Exception as exc:
            return None, f"tool_exception:{exc}"

    def run(self, query: str, memory: SessionMemory) -> PipelineResult:
        t0 = time.perf_counter()
        memory.add_user(query)

        trace: Dict[str, Any] = {
            "query": query,
            "steps": [],
            "router": {},
            "executed_tool": None,
            "tool_output": None,
            "failure": None,
            "response_path": None,
        }

        decision = self.router.route(query, memory)
        trace["router"] = decision.to_trace_dict()
        trace["memory_context_used"] = any(
            isinstance(x, str) and x.startswith("context:") for x in decision.explanation
        )
        memory.append_trace("router", trace["router"])

        tool_name: Optional[str] = None
        tool_out: Optional[Dict[str, Any]] = None
        fallback: Optional[str] = None

        low_conf = self.router.is_low_confidence(decision)
        if low_conf or decision.selected_tool == "none":
            trace["failure"] = "low_confidence_or_unknown" if low_conf else "unknown_intent"
            trace["response_path"] = "clarification"
            fallback = (
                "low_confidence_router"
                if low_conf
                else "no_tool"
            )
            tool_name = None
            tool_out = None
        else:
            tool_name = decision.selected_tool
            tool_out, err = self._execute_tool(tool_name, decision.tool_input, memory.customer_id)
            trace["executed_tool"] = tool_name
            trace["tool_output"] = tool_out
            memory.record_tool_output(tool_name or "none", tool_out or {})

            if err:
                trace["failure"] = err
                trace["response_path"] = "tool_error_safe_response"
                tool_name = "policy_handler"
                tool_out = self.tools["policy_handler"].run(
                    {
                        "query": f"Automated tool error ({err}). User said: {query}",
                    }
                )
                trace["executed_tool"] = tool_name
                trace["tool_output"] = tool_out
                memory.record_tool_output("policy_handler_fallback", tool_out)
            elif tool_out and not tool_out.get("ok", True):
                # Business-level failure: e.g. customer_not_found — still deterministic path
                trace["response_path"] = "tool_ok_false"
            else:
                trace["response_path"] = "success"

        final_text = self.response_agent.compose(
            query=query,
            decision_summary=trace["router"],
            tool_name=tool_name,
            tool_output=tool_out,
            fallback_reason=fallback,
        )

        memory.add_assistant(
            final_text,
            meta={
                "tool": tool_name,
                "intent": decision.intent,
                "confidence": decision.confidence,
            },
        )

        trace["final_response"] = final_text
        memory.append_trace("final", {"response": final_text})

        latency = time.perf_counter() - t0
        return PipelineResult(
            response=final_text,
            trace=trace,
            latency_s=latency,
            memory=memory,
        )
