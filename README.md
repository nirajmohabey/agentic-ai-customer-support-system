# Customer support routing

The service routes a support request to a tool, formats the result, and records how it made the decision. Routing follows fixed rules and runs without a language model.

---

## Problem

Support automation often collapses into either (a) a single model that “does everything,” which is hard to debug, or (b) a framework demo with hidden tool calls. Neither is credible for operations or compliance. This project shows a **small, explicit agent split** with **schemas, traces, and offline evaluation**.

---

## Why an agentic (multi-step) design?

- **Separation of concerns:** routing, tool execution, and response shaping are separate, testable units.
- **Explainability:** every query produces a structured trace (intent, confidence tier, tool, raw tool output, final text).
- **Controlled failure modes:** unknown intent, low routing confidence, and tool errors each map to defined behavior (clarification, policy/ticket path, safe messaging).

---

## Architecture

High-level components:

| Layer | Role |
|--------|------|
| **Router Agent** | Rules + keywords + regex entities + optional **session context** → intent, **confidence tier**, numeric confidence, `selected_tool`, `tool_input`, `explanation[]` |
| **Tools (3)** | `faq_search`, `account_lookup`, `policy_handler` — each with documented input/output and failure codes |
| **Orchestrator** | Fixed pipeline: query → router → (optional) tool → memory update → response agent |
| **Response Agent** | Template-based composition only (no generation) |
| **Memory** | Per-session lists: messages, tool outputs, trace steps; **routing hints** from last successful lookups |
| **Evaluation** | JSON dataset of expected intent + tool; script prints real accuracy counts |

```
User query
    -> Router Agent (deterministic)
    -> Tool execution (if allowed)
    -> Memory update
    -> Response Agent (templates)
    -> Final text + trace dict
```

Source layout:

```
src/
  agents/          # router_agent.py, response_agent.py
  tools/           # faq_retrieval, account_lookup, policy_handler + schemas
  orchestration/   # pipeline.py (SupportOrchestrator)
  memory/          # SessionMemory
  evaluation/      # dataset.json, run_eval.py
config.py
run_system.py      # CLI (primary demo)
api.py             # FastAPI wrapper (optional)
```

---

## Agent roles

### 1. Router Agent (`src/agents/router_agent.py`)

- Scores **keyword buckets** for: FAQ-like questions, account/profile, order/shipping, policy/escalation/ticket.
- Extracts **entities**: email, `ORD######`, `CUST###`.
- **Session follow-ups:** if the user omits an order id or email but phrasing indicates a follow-up (`that order`, `tracking`, `still waiting`, etc.), the router fills identifiers from `SessionMemory.get_routing_context()` (last successful order/customer lookup).
- **Tie-breaking:** when two intents share the top keyword score, a fixed priority order is applied (`policy_escalation` → `order_tracking` → `account_customer` → `faq_general`) so behavior is deterministic.
- **Confidence hierarchy (reflected in trace and numeric score):**
  - **high** — pattern / entity: explicit regex match **or** session-resolved order/email/customer id for the winning intent. Numeric confidence is ~0.88–0.99.
  - **medium** — keyword-only win with sufficient margin over the runner-up. Numeric confidence is ~0.52–0.76.
  - **low** — `unknown` intent, or **ambiguous** routing (runner-up score within 0.12 of the winner and both material). Numeric confidence is ~0.24–0.37. **All `low` tiers are treated as below threshold** (clarification path; no tool), regardless of the float, so “low” is never silently executed.
- If numeric confidence is below `config.settings.confidence_threshold` (0.45), execution is blocked even when tier is `medium` (defensive).

Trace shape (subset):

```json
{
  "intent": "order_tracking",
  "confidence": 0.98,
  "confidence_tier": "high",
  "selected_tool": "account_lookup",
  "tool_input": { "lookup_kind": "order", "identifier": "ORD000003" },
  "explanation": [
    "context:last_order_id=ORD000003",
    "entity:order_id=ORD000003",
    "tool_input.identifier='ORD000003'"
  ]
}
```

### 2. Tool layer (max three)

| Tool | Responsibility | Determinism |
|------|----------------|-------------|
| **faq_search** | CSV FAQ store, token-overlap score vs questions | Fully deterministic |
| **account_lookup** | Mock JSON customers + orders | Fully deterministic |
| **policy_handler** | Static policy snippets, separate authenticated ticket submission, escalation flags | Rule-based, deterministic |

Schemas and failure codes are documented in `src/tools/schemas.py` and tool docstrings.

### 3. Response Agent (`src/agents/response_agent.py`)

- Builds the user-visible string from tool JSON using **fixed templates**.
- Handles router fallbacks (`low_confidence_router`, `no_tool`) without inventing facts.

---

## Orchestration flow

`SupportOrchestrator.run(query, memory)` in `src/orchestration/pipeline.py`:

1. Append user turn to memory.
2. Run router with **memory** (for follow-up resolution); append router dict to memory trace.
3. Set `trace["memory_context_used"]` when any `explanation` entry starts with `context:`.
4. If low confidence / `none` tool → skip tools; response agent emits clarification.
5. Else execute exactly one tool for this turn; record output in memory.
6. On tool exception → run `policy_handler` with an error context (explicit fallback).
7. Response agent composes final text; store assistant turn + final trace.

The local CLI includes a decision trace. HTTP responses include only the answer and routing summary.

---

## Memory (minimal, real)

`SessionMemory` (`src/memory/store.py`) holds:

- `messages`: user/assistant turns with timestamps.
- `tool_outputs`: payloads from each tool invocation (used to infer **last order id** / **last customer email** for follow-ups).
- `traces`: ordered steps (`router`, `final`, …).

`get_routing_context()` retains compact routing hints from successful `account_lookup` results so a vague second turn like “Where is that order now?” can resolve to the previous `ORD######` without the user retyping it.

No vector DB, no external memory framework.

---

## Evaluation (real metrics)

Dataset: `src/evaluation/dataset.json` — **20** cases (14 straightforward + **6 difficult** queries with analyst labels).

Run:

```bash
python -m src.evaluation.run_eval
```

**Latest run (representative):**

```
Routing Accuracy: 14/20
Tool Selection Accuracy: 14/20
```

The six difficult rows are **supposed to stress the lexicon**: vague returns language, legal phrasing, SKU-style product issues, loyalty merges, colloquial “waiting on that thing,” fee waivers. On **single-turn** evaluation (no session memory), the router often returns `unknown` / `none` — which is an honest outcome for keyword-only systems.

### Failure analysis (evaluation)

| Symptom | Cause | What the system does |
|--------|--------|----------------------|
| `unknown` + `none` on hard rows | No bucket keyword overlap (e.g. “sue,” “SKU,” “loyalty,” “restocking fee”) | Clarification path; no tool call |
| “Still waiting on that thing from Tuesday” labeled wrong in offline eval | Gold label assumes **order_tracking**, but eval calls `route(query)` **without** memory | With a prior successful order lookup in-session, the same phrase routes with **high** tier via `context:last_order_id` (see trace example below) |
| Ambiguous near-ties | Two intents score similarly | `ambiguous:runner_up_close` in explanation → **low** tier → clarification |

These numbers are **computed** from the live router; they are not hard-coded. Changing rules or `dataset.json` changes the score.

---

## Failure cases (runtime)

| Condition | Behavior |
|-----------|----------|
| Unknown / low-confidence route | No tool call; clarification template |
| FAQ no match | Structured “no match” message; suggests order/email |
| Customer/order not found | Lookup failure code in tool output; response cites failure |
| Ticket queue temporarily unavailable | HTTP 503. Retry with the same idempotency key |
| Tool exception in orchestrator | `policy_handler` invoked with error context |

---

## Design tradeoffs

- **Determinism vs coverage:** Keyword routers are cheap, auditable, and repeatable, but **long-tail language** (legal threats, SKU-heavy messages, loyalty merges) falls through unless you add rules or another mechanism. We keep the gap visible in evaluation instead of hiding it behind a passing score.
- **Clarification vs false execution:** **Low tier** and **ambiguous** paths prefer **asking** over calling the wrong tool — better for trust than a confident wrong lookup.
- **Session context vs privacy:** Reusing the last order id in-session is convenient but must be bounded (we only scan recent tool outputs, not unbounded history) and should be disclosed in a real product.
- **Tie-break priority:** Policy wins keyword ties to bias toward safe escalation paths when language could be both informational and sensitive — a product choice, not a universal rule.

---

## Why not LLM-based agents (here)

- **Debuggability:** Every routing decision maps to explicit lists (`explanation`, tier, scores). With an LLM router, you get plausible text but not a stable reproducible rule set without extra guardrails.
- **Cost and ops:** No API keys, quotas, or model drift for the core path; CI and offline eval stay simple.
- **Separation of concerns:** If you later add an LLM, it should be **one optional component** (e.g. paraphrase-to-slots) with the same trace contract — not a black box that also runs tools and writes the final answer.

This project proves the **orchestration and trace shape** first; swapping the router implementation is then an engineering change, not a rewrite.

---

## Evaluation limitations (expanded)

- **Single-turn default:** `run_eval.py` does not simulate multi-turn sessions, so labels that implicitly require memory (e.g. “that thing from Tuesday”) will **look like failures** unless you extend the harness with scripted context — which is intentional: it separates “router in isolation” from “router + memory.”
- **Subjective gold labels:** “Correct” intent for borderline utterances is partly a product decision; another team might label “send this back” as FAQ vs policy. The dataset documents **notes** on hard rows for transparency.
- **Small N:** Twenty cases detect regressions and illustrate failure modes; they do **not** estimate production accuracy with statistical confidence.
- **Lexicon maintenance:** New phrasing requires new keywords or patterns — evaluation is the feedback loop for that maintenance cost.

---

## How to run

**1. Install**

```bash
pip install -r requirements.txt
```

**2. CLI (recommended)**

```bash
python run_system.py "What is your return policy?"
```

**3. Evaluation**

```bash
python -m src.evaluation.run_eval
```

**4. API**

```bash
python api.py
```

Before startup, set `SUPPORT_CUSTOMER_TOKENS` in the environment to a JSON object mapping operator-verified customer IDs to distinct random token strings of at least 32 characters. Distribute tokens privately. Missing configuration disables access. Use one worker bound to loopback or a trusted HTTPS proxy. Session limits are per worker.

Send `Authorization: Bearer <customer token>` with each request. Start with `POST /sessions` and pass the returned `session_id` with `query` to `POST /process` or `POST /chat`. Each customer can keep four sessions. Inactive sessions expire after 30 minutes. History retains at most 16 messages, eight tool outputs and 16 trace steps, each collection capped at 16 KiB. HTTP requests allow 8 KiB and queries allow 1,024 characters.

Chat provides policy information only. Submit a ticket explicitly with `POST /tickets`, a JSON `query` and an `Idempotency-Key` header containing a fresh UUID. Reuse that UUID for retries. The queue uses `data/tickets.db` with 1,024 slots and a 32 MiB database limit. It suppresses duplicate descriptions for 24 hours and purges expired entries on writes after 30 days. Each customer may create three tickets per minute and 20 per day. Source limits are six per minute and 60 per day. Historical JSON files remain untouched.

**5. Optional UI**

```bash
streamlit run app.py
```

**6. Tests**

```bash
python -m pytest tests/ -v
```

---

## Example execution trace (memory-aware follow-up)

After turn 1 (`Track ORD000003`), turn 2 (`Where is that order now?`) yields a **high** tier route using session context (`memory_context_used: true`):

```json
{
  "query": "Where is that order now?",
  "router": {
    "intent": "order_tracking",
    "confidence": 0.98,
    "confidence_tier": "high",
    "selected_tool": "account_lookup",
    "tool_input": {
      "lookup_kind": "order",
      "identifier": "ORD000003"
    },
    "explanation": [
      "context:last_order_id=ORD000003",
      "entity:order_id=ORD000003",
      "tool_input.identifier='ORD000003'"
    ]
  },
  "executed_tool": "account_lookup",
  "memory_context_used": true,
  "response_path": "success"
}
```

One-line summary (from `PipelineResult.trace_line()`):

```
Query -> intent=order_tracking -> tool=account_lookup -> result='Order ORD000003 is shipped (payment paid).' -> response='**Account / order lookup** Order ORD000003 is shipped (payment paid).'
```

---

## License / data

Mock data under `data/` is for demonstration only.
