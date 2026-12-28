import json
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

import api
from src.memory.store import SessionMemory
from src.tools.faq_retrieval import FAQRetrievalTool


def auth(key="a"):
    return {"Authorization": "Bearer " + key * 32}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPPORT_CUSTOMER_TOKENS", json.dumps({"A": "a" * 32, "B": "b" * 32}))
    monkeypatch.setattr(api.config, "DATA_DIR", tmp_path)
    api.sessions.clear()
    api.requests.clear()
    with TestClient(api.app) as transport:
        yield transport


def test_owner_and_capacity(client, monkeypatch):
    monkeypatch.setattr(api, "_MAX_SESSIONS", 1)
    assert client.post("/sessions").status_code == 401
    sid = client.post("/sessions", headers=auth()).json()["session_id"]
    assert client.post("/sessions", headers=auth("b")).status_code == 503
    assert client.get("/sessions/" + sid, headers=auth("b")).status_code == 404
    assert client.delete("/sessions/" + sid, headers=auth("b")).status_code == 404
    data = {"session_id": sid, "query": "How long does shipping take?"}
    assert client.post("/chat", headers=auth("b"), json=data).status_code == 404
    assert client.post("/process", headers=auth(), json=dict(data, session_id="absent")).status_code == 404
    assert list(api.sessions) == [sid]
    assert client.post("/process", headers=auth(), json=data).status_code == 200
    api.sessions[sid].last_seen -= 1801
    assert client.post("/sessions", headers=auth("b")).status_code == 201


def test_only_explicit_authenticated_tickets_persist(client, tmp_path):
    sid = client.post("/sessions", headers=auth()).json()["session_id"]
    query = {"query": "I need a ticket for a broken item"}
    chat = client.post("/chat", headers=auth(), json=dict(query, session_id=sid))
    assert chat.status_code == 200 and "trace" not in chat.json()
    assert not list(tmp_path.iterdir())
    key = {"Idempotency-Key": str(uuid.uuid4())}
    assert client.post("/tickets", headers=key, json=query).status_code == 401
    first = client.post("/tickets", headers={**auth(), **key}, json=query)
    assert first.status_code == 200
    for request_id in [key["Idempotency-Key"], str(uuid.uuid4())]:
        retry = client.post("/tickets", headers={**auth(), "Idempotency-Key": request_id}, json=query)
        assert retry.json() == first.json()
    assert client.post("/tickets", headers={**auth(), **key}, json={"query": "Other issue"}).status_code == 409
    for i, expected in enumerate([200, 200, 429]):
        response = client.post("/tickets", headers={**auth(), "Idempotency-Key": str(uuid.uuid4())},
                               json={"query": f"Report {i}"})
        assert response.status_code == expected
    with sqlite3.connect(tmp_path / "tickets.db") as db:
        assert db.execute("select count(*) from tickets where owner='A'").fetchone() == (3,)
    db.close()


def test_bounded_requests_and_memory(client):
    assert client.post("/process", headers=auth(), content=iter([b" " * 5000] * 2)).status_code == 413
    assert client.post("/process", headers=auth(), json={"query": "q"*1025, "session_id": "short"}).status_code == 422
    mem = SessionMemory()
    mem.record_tool_output("account_lookup", {"ok": True, "record_type": "order", "data": {"order_id": "order"}})
    for _ in range(32):
        mem.add_user("a" * 1024)
        mem.record_tool_output("faq", {"detail": "b" * 1024})
        mem.append_trace("summary", {"data": "c" * 1024})
    assert all(len(json.dumps(rows).encode()) <= 16384 for rows in [mem.messages, mem.tool_outputs, mem.traces])
    assert mem.get_routing_context()["last_order_id"] == "order"
    assert len(FAQRetrievalTool._tokens(" ".join(str(i) for i in range(200)))) <= 128


def test_chat_rejects_partial_and_ambiguous_followups(client, monkeypatch):
    from src.tools.account_lookup import AccountLookupTool

    (api.config.DATA_DIR / "customers.json").write_text(json.dumps([
        {"customer_id": "CUST001", "email": "john.doe@example.com", "name": "John Doe"},
        {"customer_id": "CUST002", "email": "jane.doe@example.com", "name": "Jane Doe"},
    ]))
    monkeypatch.setitem(api.orchestrator.tools, "account_lookup", AccountLookupTool())
    sid = client.post("/sessions", headers=auth()).json()["session_id"]

    def ask(query):
        result = client.post("/chat", headers=auth(), json={"query": query, "session_id": sid})
        assert result.status_code == 200
        return result.json()["response"]

    assert "John Doe" in ask("Show account for JOHN.DOE@example.com")
    for value in ("doe@example.com", "john.doe@", "CUST00", "CUST001x",
                  "john.doe@example.com and jane.doe@example.com"):
        response = ask(f"Show account for {value}")
        assert "John Doe" not in response and "Jane Doe" not in response
        assert "email" in response.lower() or "clarif" in response.lower()
