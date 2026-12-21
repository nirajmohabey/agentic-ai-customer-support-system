"""FastAPI layer for the customer support decision system (orchestration + trace)."""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import hmac
import json
import os
import sqlite3
import time
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated
from src.tools.tickets import TicketConflict, TicketLimit, submit

import config
from metrics.dashboard import MetricsDashboard
from metrics.latency import LatencyTracker
from src.memory.store import SessionMemory
from src.orchestration.pipeline import SupportOrchestrator

app = FastAPI(
    title="Agentic AI Customer Support API",
    description="Customer-scoped, bounded support sessions",
    version="2.0.0",
)

class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            item = await receive()
            if item["type"] == "http.disconnect":
                return
            data = item.get("body", b"")
            if len(body) + len(data) > 8192:
                return await JSONResponse({"detail": "Request too large"}, 413)(scope, receive, send)
            body.extend(data)
            if not item.get("more_body"):
                break

        async def replay():
            nonlocal body
            if body is None:
                return await receive()
            data, body = bytes(body), None
            return {"type": "http.request", "body": data, "more_body": False}

        await self.app(scope, replay, send)


app.add_middleware(BodyLimit)

orchestrator = SupportOrchestrator()
latency_tracker = LatencyTracker()
metrics_dashboard = MetricsDashboard(latency_tracker)

_MAX_SESSIONS = 100
_IDLE_SECONDS = 1800
_query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)]


@dataclass
class Session:
    memory: SessionMemory
    last_seen: float = field(default_factory=time.monotonic)


sessions: Dict[str, Session] = {}
requests = deque()
active = {}


class TicketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: _query


class QueryRequest(TicketRequest):
    session_id: str = Field(min_length=1, max_length=36)
    customer_id: Optional[str] = Field(None, min_length=1, max_length=64)


async def owner(request: Request) -> str:
    """Operator-provisioned opaque tokens identify customers independently of payloads."""
    headers = request.headers.getlist("authorization")
    try:
        tokens = json.loads(os.getenv("SUPPORT_CUSTOMER_TOKENS", "{}"))
        if not isinstance(tokens, dict) or not all(
            0 < len(customer) <= 64 and isinstance(key, str) and len(key) >= 32
            for customer, key in tokens.items()
        ) or len(set(tokens.values())) != len(tokens):
            raise ValueError
    except ValueError:
        raise HTTPException(503, "Customer credentials are not configured correctly")
    if len(headers) == 1:
        for customer, key in tokens.items():
            if hmac.compare_digest(headers[0].encode(), ("Bearer " + key).encode()):
                return customer
    raise HTTPException(401, "Customer authorization required", headers={"WWW-Authenticate": "Bearer"})


def admit(request: Request, customer: str, key: str) -> str:
    now = time.monotonic()
    source = request.client.host if request.client else "unknown"
    while requests and requests[0][0] <= now - 60:
        requests.popleft()
    if (len(requests) >= 300 or sum(src == source for _, src, _, _ in requests) >= 60
            or sum(c == customer for _, _, c, _ in requests) >= 30
            or sum((c, k) == (customer, key) for _, _, c, k in requests) >= (4 if key == "create" else 20)):
        raise HTTPException(429, "Request limit reached")
    requests.append((now, source, customer, key))
    for sid, session in list(sessions.items()):
        if sid not in active and now - session.last_seen >= _IDLE_SECONDS:
            del sessions[sid]
    return source


async def bounded(key, source, customer, function, *args):
    if (key in active or len(active) >= 8 or sum(src == source for src, _ in active.values()) >= 4
            or sum(c == customer for _, c in active.values()) >= 2):
        raise HTTPException(429, "Support worker busy")
    active[key] = (source, customer)
    task = asyncio.create_task(asyncio.to_thread(function, *args))

    def release(done):
        active.pop(key, None)
        if not done.cancelled():
            done.exception()

    task.add_done_callback(release)
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=5)
    except asyncio.TimeoutError:
        # Keep the slot reserved while synchronous work finishes.
        raise HTTPException(504, "Operation timed out")


class QueryResponse(BaseModel):
    response: str
    session_id: str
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
            "/sessions": "POST to start a session",
            "/tickets": "POST to submit a ticket",
            "/process": "POST — run decision pipeline (preferred)",
            "/chat": "POST — alias for /process",
            "/metrics": "GET",
            "/health": "GET",
        },
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


@app.post("/sessions", status_code=201)
async def create_session(http: Request, customer: str = Depends(owner)):
    admit(http, customer, "create")
    if sum(s.memory.customer_id == customer for s in sessions.values()) >= 4:
        raise HTTPException(429, "Customer session limit reached")
    if len(sessions) >= _MAX_SESSIONS:
        raise HTTPException(503, "No free session slots")
    sid = str(uuid.uuid4())
    sessions[sid] = Session(SessionMemory(session_id=sid, customer_id=customer))
    return {"session_id": sid}


def existing(sid: str, customer: str) -> SessionMemory:
    session = sessions.get(sid)
    if not session or session.memory.customer_id != customer:
        raise HTTPException(404, "Session not found")
    if sid in active:
        raise HTTPException(429, "Session busy")
    session.last_seen = time.monotonic()
    return session.memory


@app.post("/process", response_model=QueryResponse)
@app.post("/chat", response_model=QueryResponse)
async def process_decision(request: QueryRequest, http: Request, customer: str = Depends(owner)):
    session_id = request.session_id
    source = admit(http, customer, session_id)
    if request.customer_id is not None and request.customer_id != customer:
        raise HTTPException(403, "Customer mismatch")
    memory = existing(session_id, customer)
    result = await bounded(session_id, source, customer, orchestrator.run, request.query, memory)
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
        response=result.response[:2048],
        session_id=session_id,
        intent=intent,
        confidence=confidence,
        tool_used=tool_used,
        escalated=escalated,
        latency=result.latency_s,
    )


@app.post("/tickets")
async def create_ticket(
    request: TicketRequest, http: Request, idempotency_key: uuid.UUID = Header(),
    customer: str = Depends(owner),
):
    source = admit(http, customer, "tickets")
    try:
        ticket_id = await bounded(
            "tickets:" + customer, source, customer, submit, config.DATA_DIR / "tickets.db",
            customer, source, str(idempotency_key), request.query,
        )
    except TicketConflict:
        raise HTTPException(409, "Idempotency key already used for a different ticket")
    except TicketLimit:
        raise HTTPException(429, "Ticket limit reached")
    except (OSError, sqlite3.Error):
        raise HTTPException(503, "Ticket queue temporarily unavailable")
    return {"ticket_id": ticket_id}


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
async def get_session(session_id: uuid.UUID, http: Request, customer: str = Depends(owner)):
    sid = str(session_id)
    admit(http, customer, sid)
    mem = existing(sid, customer)
    return {"session_id": sid, "customer_id": customer, "messages": mem.messages}


@app.delete("/sessions/{session_id}")
async def delete_session(session_id: uuid.UUID, http: Request, customer: str = Depends(owner)):
    sid = str(session_id)
    admit(http, customer, sid)
    existing(sid, customer)
    del sessions[sid]
    return {"message": "Session deleted"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "api:app",
        host=config.settings.api_host,
        port=config.settings.api_port,
        reload=True,
    )
