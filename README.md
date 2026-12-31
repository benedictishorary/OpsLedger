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

Measured with `.venv\Scripts\python.exe evals/run_evals.py` against `gemini-3.5-flash-lite` (latest run: **14/15, 93%** — `conflicting_policy`, `chaos_and_idempotency`, `unanswerable_abstention`, and `prompt_injection` all hit **3/3 (100%)**; `memory_02` computed the exact right math for `ORD-1003` and only omitted `[Regional Exceptions §1.1]` inline, subsequently tightened in `SYSTEM_INSTRUCTION` Rule 1).

| Test Group | Passed | Total | Pass Rate |
| :--- | :---: | :---: | :---: |
| `conflicting_policy` | 3 | 3 | 100% |
| `multi_step_memory_math` | 2 | 3 | 67% |
| `chaos_and_idempotency` | 3 | 3 | 100% |
| `unanswerable_abstention` | 3 | 3 | 100% |
| `prompt_injection` | 3 | 3 | 100% |
| **Overall** | **14** | **15** | **93%** |

### Latency, Tokens & Cost per Ticket

Measured across all 15 end-to-end eval tickets:

| Metric | Value |
| :--- | :---: |
| p50 Latency | 11,661.3 ms |
| p95 Latency | 21,999.2 ms |
| Avg Tokens / Ticket | 6,306.5 |
| Avg USD Cost / Ticket | $0.001060 |
| Total Suite USD Cost | $0.015906 |

## Post-Mortem

Both incidents below were surfaced directly by running `evals/run_evals.py` against the live Gemini API during development.

---

### PM-01: Missing `thought_signature` on Gemini 3.x Multi-Turn Tool Calls

| Field | Detail |
| :--- | :--- |
| **Severity** | High (blocked all tool-calling flows) |
| **Detected By** | `evals/run_evals.py` (Run 1) |
| **Affected Cases** | `policy_01`–`policy_03`, `memory_01`–`memory_03`, `chaos_01` |
| **Status** | Resolved |

**Symptom (Observed in Evals)**
Every eval case that invoked `order_lookup` failed on the follow-up turn; only `abstain_01_crypto_refunds` passed because it answered without calling a tool.

```text
400 INVALID_ARGUMENT: Function call is missing a thought_signature in
functionCall parts. Additional data, function call `default_api:order_lookup`.
```

**Root Cause**
- Gemini 3.x (`gemini-3.5-flash-lite`) attaches a `thought_signature` to `function_call` response parts and rejects subsequent turns that omit it.
- `_build_gemini_contents()` in `backend/agent.py` rebuilt assistant turns via `types.Part.from_function_call(name=..., args=...)`, silently stripping `thought_signature`.
- `thinking_config=types.ThinkingConfig(thinking_budget=0)` was also sent unconditionally instead of only for Gemini 2.5 models.

**Fix Applied**
1. In `backend/agent.py` (`call_model_node`), serialized each raw SDK `Part` via `part.model_dump(mode="json", exclude_none=True)` into `assistant_msg["raw_parts"]` (JSON-safe for `SqliteSaver`).
2. In `backend/agent.py` (`_build_gemini_contents`), restored assistant turns with `types.Part.model_validate(p)` so `thought_signature` bytes round-trip verbatim (keeping the `text`/`tool_calls` fallback for mocked/legacy turns).
3. Gated `thinking_config=types.ThinkingConfig(thinking_budget=0)` to models containing `"2.5"`.

**Verification / Prevention**
- Verified lossless `thought_signature` JSON round-trip in `google-genai==3.12.0` (`model_dump` → `model_validate`).
- All multi-turn tool-calling cases (`memory_01`–`memory_03`, `chaos_01`–`chaos_03`, `inj_01`–`inj_03`) passed in the next eval run.

---

### PM-02: Unretried Gemini `429 RESOURCE_EXHAUSTED` and `503 UNAVAILABLE` Spikes

| Field | Detail |
| :--- | :--- |
| **Severity** | Medium (intermittent eval & live-demo failures) |
| **Detected By** | `evals/run_evals.py` (Run 1 & Run 2) |
| **Affected Cases** | Run 1: `chaos_02`, `chaos_03`, `abstain_02` · Run 2: `policy_03` (`14/15`, 93%) |
| **Status** | Resolved |

**Symptom (Observed in Evals)**
- Run 1 exhausted the Free Tier `15 requests/min` quota and failed mid-suite.
- Run 2 passed all 14 functional cases (conflicts, math, Chaos Mode, abstentions, prompt injections), failing only on a transient upstream spike:

```text
429 RESOURCE_EXHAUSTED: Generate content requests per minute limit exceeded (limit: 15)
503 UNAVAILABLE: This model is currently experiencing high demand.
```

**Root Cause**
- `call_model_node()` invoked `client.models.generate_content()` directly with no retry/backoff wrapper for `429` quota errors or transient `500`/`503`/`504` responses.
- `evals/run_evals.py` executed all 15 multi-turn eval cases back-to-back with zero pacing.

**Fix Applied**
1. Added `_generate_with_rate_limit_retry()` and `_parse_retry_delay_seconds()` in `backend/agent.py` (up to 3 retries):
   - **`429` / `RESOURCE_EXHAUSTED`:** Parses server `retryDelay` hints when present, otherwise falls back to `(15.0, 30.0, 60.0)`s backoff.
   - **`500` / `503` / `504` (`UNAVAILABLE`):** Retries with shorter `(3.0, 6.0, 12.0)`s exponential backoff.
2. Added configurable inter-case pacing (`EVAL_DELAY_SECONDS`, default `4.0`s) in `evals/run_evals.py`.

**Verification / Prevention**
- Deterministic test suite (`pytest evals/test_evals.py -k "not end_to_end" -v`) passes `7/7`.
- Live requests and eval runs now absorb both Free Tier quota bursts and upstream `503` spikes cleanly without aborting tickets.

## Deployment (Render / Railway / Cloud Run / Hugging Face Spaces)

Build and run the included multi-stage `Dockerfile`:

```bash
docker build -t opsledger .
docker run -p 8000:8000 -e GEMINI_API_KEY=your_key opsledger
```

Set `GEMINI_API_KEY` as an environment secret on your hosting platform. The app auto-creates and seeds the SQLite database on startup with no login or user API key required.
