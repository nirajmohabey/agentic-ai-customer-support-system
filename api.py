"""FastAPI layer for the customer support decision system (orchestration + trace)."""
from __future__ import annotations

import uuid
from collections import OrderedDict
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import config
from metrics.dashboard import MetricsDashboard
from metrics.latency import LatencyTracker
from src.memory.store import SessionMemory
from src.orchestration.pipeline import SupportOrchestrator

app = FastAPI(
    title="Agentic AI Customer Support API",
    description="Explicit multi-agent decision pipeline with full query traces",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

orchestrator = SupportOrchestrator()
latency_tracker = LatencyTracker()
metrics_dashboard = MetricsDashboard(latency_tracker)

# Cap in-memory sessions (LRU: evict least-recently-used when at capacity).
_MAX_SESSIONS = 100
sessions: OrderedDict[str, SessionMemory] = OrderedDict()


class QueryRequest(BaseModel):
    query: str
    session_id: Optional[str] = None
    customer_id: Optional[str] = None


class QueryResponse(BaseModel):
    response: str
    session_id: str
    trace: Dict[str, Any]
    intent: Optional[str] = None
    confidence: Optional[float] = None
    tool_used: Optional[str] = None
    escalated: bool = False
    latency: float


class MetricsResponse(BaseModel):
    summary: Dict[str, Any]
    tool_stats: Dict[str, Dict[str, float]]


@app.get("/")
async def root():
    return {
        "message": "Agentic AI Customer Support API (decision system)",
        "version": "2.0.0",
        "endpoints": {
            "/process": "POST — run decision pipeline (preferred)",
            "/chat": "POST — alias for /process",
            "/metrics": "GET",
            "/health": "GET",
        },
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


def _get_memory(session_id: str, customer_id: Optional[str]) -> SessionMemory:
    if session_id in sessions:
        sessions.move_to_end(session_id)
        mem = sessions[session_id]
    else:
        while len(sessions) >= _MAX_SESSIONS:
            sessions.popitem(last=False)
        mem = SessionMemory(session_id=session_id)
        sessions[session_id] = mem
    if customer_id:
        mem.customer_id = customer_id
    return mem


def _handle(request: QueryRequest) -> QueryResponse:
    session_id = request.session_id or str(uuid.uuid4())
    memory = _get_memory(session_id, request.customer_id)
    result = orchestrator.run(request.query, memory)
    latency_tracker.record("total", result.latency_s)

    router = result.trace.get("router") or {}
    tool_used = result.trace.get("executed_tool") or router.get("selected_tool")
    intent = router.get("intent")
    confidence = router.get("confidence")

    escalated = tool_used == "policy_handler" and any(
        (a.get("action") == "escalation")
        for a in (result.trace.get("tool_output") or {}).get("actions") or []
    )

    metrics_dashboard.record_query(
        confidence=confidence,
        tool_used=tool_used,
        escalated=escalated,
    )

    return QueryResponse(
        response=result.response,
        session_id=session_id,
        trace=result.trace,
        intent=intent,
        confidence=confidence,
        tool_used=tool_used,
        escalated=escalated,
        latency=result.latency_s,
    )


@app.post("/process", response_model=QueryResponse)
async def process_decision(request: QueryRequest):
    try:
        return _handle(request)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/chat", response_model=QueryResponse)
async def chat_alias(request: QueryRequest):
    """Backward-compatible path for Streamlit and older clients."""
    return await process_decision(request)


@app.get("/metrics", response_model=MetricsResponse)
async def get_metrics():
    try:
        return MetricsResponse(
            summary=metrics_dashboard.get_summary(),
            tool_stats=metrics_dashboard.get_tool_stats(),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/sessions/{session_id}")
async def get_session(session_id: str):
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    sessions.move_to_end(session_id)
    mem = sessions[session_id]
    return {
        "session_id": session_id,
        "customer_id": mem.customer_id,
        "messages": mem.messages,
        "tool_outputs": mem.tool_outputs,
        "traces": mem.traces,
    }


@app.delete("/sessions/{session_id}")
async def delete_session(session_id: str):
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    sessions.pop(session_id)
    return {"message": "Session deleted"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "api:app",
        host=config.settings.api_host,
        port=config.settings.api_port,
        reload=True,
    )
