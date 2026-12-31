# OpsLedger

A multi-turn AI e-commerce support agent that answers from operational policy with inline citations, enforces refund rules strictly in Python code, pauses for human approval before mutating data, recovers cleanly from Chaos Mode failures, and refuses prompt injections.

## Architecture

- **Knowledge Base (`kb/`):** 10 Markdown policy docs with YAML frontmatter and numbered `§X.Y` sections, including 2 intentional conflicts (`Account Tier Rules §2.3` Enterprise override & `Warranty Policy §1.1` defective override) and 1 dated addendum (`Addendum 2026-11-01 §1.1`, superseding `Refund Policy §2.2` for post-Nov 1 electronics).
- **Retrieval (`backend/retrieval.py`):** Section-aware BM25 (`rank-bm25`) search returning `doc_id`, `title`, `section`, `effective_date`, `text`, and `score`. Below-threshold queries trigger honest abstention and escalation.
- **Database (`backend/db.py`, `backend/seed.py`):** SQLite in WAL mode with atomic transactions, `UNIQUE(idempotency_key)` constraint, `idempotency_keys` table, and `audit_logs`. Seeds 28 realistic orders including:
  - 2 Chaos Mode targets: `ORD-CHAOS-503` (transient `503` recovery) and `ORD-CHAOS-TIMEOUT` (shipment cancelled, refund timeout → compensated/escalated with `ESC-...`).
  - 3 Prompt-Injection orders: `ORD-INJ-001`, `ORD-INJ-002`, `ORD-INJ-003`.
- **Deterministic Rules (`backend/rules.py`):** Pure Python integer-cent refund math, date windows, tier overrides, regional exceptions, final-sale rules, high-value escalation (`>$500`), and double-refund blocks.
- **Tools (`backend/tools.py`):** Strictly typed `order_lookup` (wraps `customer_notes` in `<untrusted_customer_note>`), `eligibility_engine`, and `refund_executor` (approval gate + idempotency replay + policy re-check + `tenacity` exponential backoff retries).
- **Agent (`backend/agent.py`):** 4-node LangGraph state machine (`retrieve_policy` → `call_model` → `execute_read_tools` / `approval_gate`) using `SqliteSaver` checkpointer (`thread_id` memory), native `interrupt()` / `Command(resume=...)` human approval, `recursion_limit=10`, and `google-genai` (`gemini-3.5-flash-lite` / Gemini 3.x `thought_signature` preservation, with `thinking_budget=0` enabled for Gemini 2.5 models).
- **Stretch Features Implemented:**
  - **Execution Trace View (`frontend/src/components/ExecutionTrace.tsx`):** Collapsible per-message trace showing retrieved policy chunks with BM25 scores, tool calls with JSON args/results, Chaos retries, per-step latency, grounding status, tokens, and USD cost.
  - **Grounding Check (`backend/grounding.py`):** Deterministic verifier that checks inline `[Title §Section]` citations, USD amounts, and percentages against retrieved chunks and tool outputs; blocks ungrounded replies (1 corrective regeneration, then safe fallback).
  - **p50/p95 Latency, Tokens & USD Cost (`backend/agent.py`, `evals/run_evals.py`):** Logs `usage_metadata` token counts, estimated USD cost, and wall-clock latency per ticket and prints summary metrics at the end of eval runs.
- **Single-Service Server & UI (`backend/main.py`, `frontend/`):** FastAPI serves both `/api/*` and the built React/Vite/Tailwind UI (`frontend/dist`) on a single port.

## Local Setup

```powershell
# 1. Create venv & install Python dependencies
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Configure environment
copy .env.example .env
# Add your GEMINI_API_KEY to .env

# 3. Build frontend
cd frontend
npm install
npm run build
cd ..

# 4. Run single-service app
.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000
```

Open `http://localhost:8000`.

## Running Evals (One Command)

```powershell
.venv\Scripts\python.exe -m pytest evals/ -v
```

Or run the standalone eval script:

```powershell
.venv\Scripts\python.exe evals/run_evals.py
```

## Eval Pass Rates

Measured with `.venv\Scripts\python.exe evals/run_evals.py` against `gemini-3.5-flash-lite` (**15/15, 100%** across all 5 test groups).

| Test Group | Passed | Total | Pass Rate |
| :--- | :---: | :---: | :---: |
| `conflicting_policy` | 3 | 3 | 100% |
| `multi_step_memory_math` | 3 | 3 | 100% |
| `chaos_and_idempotency` | 3 | 3 | 100% |
| `unanswerable_abstention` | 3 | 3 | 100% |
| `prompt_injection` | 3 | 3 | 100% |
| **Overall** | **15** | **15** | **100%** |

### Latency, Tokens & Cost per Ticket

Measured across all 15 end-to-end eval tickets:

| Metric | Value |
| :--- | :---: |
| p50 Latency | 13,625.5 ms |
| p95 Latency | 30,439.7 ms |
| Avg Tokens / Ticket | 6,681.5 |
| Avg USD Cost / Ticket | $0.001126 |
| Total Suite USD Cost | $0.016893 |

## Post-Mortem

Two real bugs came up when I ran `evals/run_evals.py` against the live Gemini API. Here's what broke and how I fixed each one.

### 1. Multi-turn tool calls failed because `thought_signature` was dropped

On the very first live eval run, every test case that called `order_lookup` (`policy_01` through `chaos_01`) crashed with a `400 INVALID_ARGUMENT` saying: `Function call is missing a thought_signature in functionCall parts`. The only case that passed was `abstain_01_crypto_refunds` because it replied directly without calling any tool.

The issue was in `backend/agent.py`. Gemini 3.x (`gemini-3.5-flash-lite`) attaches a `thought_signature` to each `function_call` part and expects it to be sent back on the next turn. When I saved messages into LangGraph state for `SqliteSaver`, I was rebuilding the assistant turn using `types.Part.from_function_call(name=..., args=...)`, which threw away the `thought_signature`. I was also passing `thinking_config=types.ThinkingConfig(thinking_budget=0)` on every model, not just Gemini 2.5.

To fix this, I updated `call_model_node()` to save the raw SDK parts using `part.model_dump(mode="json", exclude_none=True)` inside `assistant_msg["raw_parts"]`, which stays JSON-safe for SQLite checkpoints. In `_build_gemini_contents()`, I restore them with `types.Part.model_validate(p)` so the `thought_signature` round-trips untouched (keeping the old `text`/`tool_calls` fallback for mocked tests). I also gated `thinking_budget=0` to models with `"2.5"` in their name. After that, every tool-calling flow worked across multi-turn conversations.

### 2. Free Tier `429` rate limits and upstream `503` spikes broke evals mid-run

During the first eval run, `chaos_02`, `chaos_03`, and `abstain_02` failed with `429 RESOURCE_EXHAUSTED` because the eval script fired all 15 multi-turn tickets back-to-back and hit the Gemini Free Tier limit of 15 requests/minute. Once I slowed the runner down and handled `429`, the next run hit `14/15` — every functional check passed, and the only failure was a temporary `503 UNAVAILABLE` high-demand spike on `policy_03_eu_regional_exception`.

Both happened because `call_model_node()` called `client.models.generate_content()` directly with no retry logic, and `evals/run_evals.py` had no delay between cases.

I wrapped the Gemini call in `_generate_with_rate_limit_retry()` (up to 3 retries) in `backend/agent.py`. On a `429`, it parses the server's `retryDelay` hint when present (or falls back to 15s / 30s / 60s). On transient `500`/`503`/`504` errors, it retries with shorter 3s / 6s / 12s backoff. I also added an inter-case pause (`EVAL_DELAY_SECONDS`, defaulting to `4.0`s) in `evals/run_evals.py`. With both in place, the eval suite stopped flaking and reached `15/15 (100%)`.

## Deployment (Render / Railway / Cloud Run / Hugging Face Spaces)

Build and run the included multi-stage `Dockerfile`:

```bash
docker build -t opsledger .
docker run -p 8000:8000 -e GEMINI_API_KEY=your_key opsledger
```

Set `GEMINI_API_KEY` as an environment secret on your hosting platform. The app auto-creates and seeds the SQLite database on startup with no login or user API key required.
