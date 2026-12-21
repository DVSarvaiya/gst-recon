# GST Invoice Reconciliation Platform

A multi-tenant web application that ingests a client's purchase register and GSTR-2B, reconciles them deterministically across a multi-stage matching pipeline, explains flagged mismatches using a LangGraph AI agent team with `pgvector` RAG citations, and keeps the accountant in control via durable human-in-the-loop approval pauses.

> **Disclaimer:** This project is built on synthetic data for educational and engineering demonstration purposes. The knowledge base and rule explanations are reference material, not legal or tax advice.

---

## Current Status & Implemented Features

### 1. Deterministic Ingestion & Matching (`apps/api/app/ingestion`, `apps/api/app/matching`)
- **GSTIN Validator:** 15-character structure, valid state codes, and mod-36 checksum validation.
- **Normalization:** Canonicalizes invoice numbers (e.g., `INV/0042`, `INV-42`, and `42` align while preserving custom prefixes), parses multi-format dates and formatted currency amounts, and masks PAN-like tokens before LLM prompts.
- **Parsers & Templates:** CSV/XLSX purchase registers with reusable per-tenant column mapping templates (`mapping_templates`, including per-template `tolerance_amount` and `date_window_days`) and GST portal-style GSTR-2B JSON (`data.docdata.b2b`).
- **One-to-One Matching Engine (`apps/api/app/matching/stages.py`):** 7 sequential passes (`exact -> tolerance -> tax_split -> period_check -> fuzzy_invoice (rapidfuzz) -> fuzzy_gstin -> leftovers: missing_in_2b, missing_in_books, duplicate`). Low-confidence fuzzy pairs route to **Needs Review**.
- **Period Carry-Forward & IMS Actions:** Unresolved items carry forward idempotently to the next period (`POST /reconciliations/{id}/carry-forward`), and invoices track an IMS action (`pending`, `accepted`, `rejected`).

### 2. Multi-Tenant Auth, RBAC, Worker & Database (`apps/api/app/core`, `apps/api/app/db`, `apps/api/app/worker.py`)
- **Roles & Auth:** `admin`, `accountant`, and `viewer` enforced via HS256 JWT (`require_roles`) and verified on page load via `GET /auth/me` (`useAuth.tsx`, clearing invalid/expired sessions on `401`). Production startup rejects default or `<32`-char `JWT_SECRET_KEY`.
  - *Security Trade-off:* The web client stores the bearer token in `localStorage` rather than `httpOnly` cookies to avoid cross-origin CSRF complexity between Next.js and FastAPI; this relies on strict React XSS avoidance and CSP in production.
- **Tenant Isolation:** Every tenant table carries `tenant_id`, enforced via `TenantContext` (`tenant.py`), and `pgvector` queries filter strictly by `tenant_id IS NULL` (`scope="rules"`) or `tenant_id = :tenant_id` (`scope="sop"`).
- **RQ Background Worker & Redis Rate Limiting:** Uploads and reconciliations enqueue onto Redis RQ (`recon` queue in `worker.py`) using a dedicated sync DB session (`queued -> parsing/running -> done/failed`). AI endpoints enforce per-tenant fixed-window limits in Redis (`INCR` + `EXPIRE`).
- **PostgreSQL + `pgvector` Retrieval (`apps/api/app/ai/rag`):** Batch-embeds chunks with `fastembed` (`BAAI/bge-small-en-v1.5`, **384 dimensions**) into `kb_chunks.embedding` with an HNSW `vector_cosine_ops` index. Queries embed only the incoming question, fetch top-20 cosine candidates from `pgvector` (`vector_candidates`), rerank with keyword overlap and exact GST section/rule boosts, return top-4, and refuse below `RAG_MIN_SIMILARITY` (`"not found in the knowledge base"`).

### 3. LangGraph AI Agents & Assistant (`apps/api/app/ai`)
- **Provider-Agnostic LLM Client (`llm.py`):** Supports any OpenAI-compatible provider via `.env` (`groq`, `gemini`, `openrouter`, `ollama`, `openai`), with **Groq** (`openai/gpt-oss-120b`) configured by default and zero-cost `fastembed` (`BAAI/bge-small-en-v1.5`) embeddings.
- **Per-Discrepancy Durable HITL Workflow (`graph.py`):**
  - Rule-based Supervisor + read-only `Investigator` (classifies from raw invoice fields, GSTIN checks, vendor history, and `similar_invoices` — no `discrepancy_type` shortcut; records real token usage and `used_fallback` badge), `Policy (RAG)` (`CitedPassage`), and `Communicator` (Pydantic `EmailDraft` with `subject` and `body`, never auto-sent).
  - Pauses at `human_review` via LangGraph `interrupt()` backed by a startup `ConnectionPool` + `PostgresSaver` (`autocommit=True`, `prepare_threshold=0`, `row_factory=dict_row`) using stable `thread_id = item-{id}`. Resuming via `POST /items/{id}/decision` inspects `graph.get_state(config)` and returns `409` if nothing is pending.
- **Reconciliation Assistant (`chat_graph.py`, `routers/assistant.py`):**
  - **Two Modes:** `Client Data & SOPs` vs `GST Rules & Regulations`, querying `pgvector` asynchronously per mode.
  - **Guardrails & History:** Rejects gibberish/greetings, blocks offensive prompts, attaches `Related items` only when matched, persists sessions/messages per `(tenant_id, user_id)` in PostgreSQL, and supports configurable auto-delete retention (`7`, `30`, `90`, `365` days, or `Never`).

### 4. Web App (`apps/web`)
- Next.js 15 (App Router), TypeScript, Tailwind CSS v4 (Light/Dark theme), TanStack Table, and Recharts across 12 routes (`/`, `/login`, `/upload`, `/review`, `/items/[id]`, `/needs-review`, `/vendors`, `/assistant`, `/knowledge`, `/reports`).

---

## Architecture

```mermaid
flowchart LR
  UI["Next.js 15 Web UI"] --> API["FastAPI API + SSE"]
  API --> Redis["Redis (RQ Queue + Rate Limit)"]
  Redis --> Worker["RQ Worker (Upload & Recon)"]
  API --> PG["PostgreSQL 16 + pgvector (HNSW 384-d) + PostgresSaver"]
  Worker --> PG
  API --> LG["LangGraph HITL Agents (Investigate -> Policy RAG -> Draft Email -> Interrupt)"]
  LG --> PG
  LG --> LLM["OpenAI-Compatible LLM (Groq / OpenAI / Ollama)"]
```

- **Services in `docker-compose.yml`:** `web` (`:3000`), `api` (`:8000`), `worker` (`app.worker`), `db` (`pgvector/pgvector:pg16`, `:5432`), `redis` (`redis:7-alpine`, `:6379`), `adminer` (`:8080`).

---

## Quick Start (Docker Compose)

1. Copy environment variables and optionally add a Groq API key (`https://console.groq.com/keys`):
   ```bash
   cp .env.example .env
   ```
2. Start all services:
   ```bash
   docker compose up --build
   ```
3. Open **Web UI** (`http://localhost:3000`), **API Docs** (`http://localhost:8000/docs`), or **Adminer** (`http://localhost:8080`).

### Demo Accounts (Password: `demo1234`)
- `meera@apextrading.in` — **Accountant** (uploads, AI analysis, decisions, SOP upload, carry-forward, IMS actions)
- `shah@apextrading.in` — **Viewer** (read-only dashboards, reports, assistant)
- `admin@apextrading.in` — **Admin** (full access including deleting client SOPs)

---

## Local Development, Synthetic Data & Evaluations

### Migrations, KB Indexing & Backend Tests
```bash
/opt/homebrew/bin/python3.12 -m venv .venv
source .venv/bin/activate
pip install -r apps/api/requirements.txt

cd apps/api && alembic -c app/db/alembic.ini upgrade head && cd ../..
PYTHONPATH=apps/api:. pytest apps/api/tests -v --cov=apps/api/app --cov-report=term-missing
```

### Synthetic Data & Honest Eval Scripts
```bash
PYTHONPATH=apps/api:. python -m data_gen.generate --out data_gen/output --seed 2026 --noise-level 0.25
PYTHONPATH=apps/api:. python -m evals.matcher_eval --seed 2026 --min-f1 0.90
PYTHONPATH=apps/api:. python -m evals.rag_eval --split test --mode fallback --min-hit-rate 0.85
PYTHONPATH=apps/api:. python -m evals.rag_eval --split test --mode llm --delay 9.0 --min-hit-rate 0.85
PYTHONPATH=apps/api:. python -m evals.agent_eval --mode fallback --min-accuracy 0.80
PYTHONPATH=apps/api:. python -m evals.agent_eval --mode llm --limit 80 --batch-size 20 --delay 13.5
PYTHONPATH=apps/api:. python -m evals.agent_eval --mode llm --limit 80 --cached-only
PYTHONPATH=apps/api:. python -m evals.report
```

### Frontend Checks
```bash
cd apps/web
npm install
npm run typecheck
npm run lint
npm run build
```

---

## Measured Evaluation Results

<!-- EVAL_RESULTS_START -->
| Suite | Scope | Target | Measured Result |
| :--- | :--- | :--- | :--- |
| **Matcher Eval** (`evals/matcher_eval.py`) | 1574 items (seed=2026, noise=0.25) | `F1 >= 0.90` | **P 1.0000, R 1.0000, F1 1.0000** (Hard cases: 1.0) |
| **RAG Retrieval** (`evals/rag_eval.py`, `test` split via pgvector) | 18 in-corpus (9 paraphrases) + 6 out-of-corpus | `Hit@4 >= 0.85` | **Hit@4 0.9444, MRR 0.8796, Paraphrase 0.8889, OOC Refusal 0.8333** |
| **RAG Generation** (`evals/rag_eval.py`, `llm`) | Citation grounding & OOC refusal (`test` split) | Grounded citations | **Citation Grounding 0.9444, OOC Refusal 1.0000** |
| **Agent Eval (Fallback)** (`evals/agent_eval.py`) | 80 items (seed=2026, noise=0.25, no `discrepancy_type` hint) | `Acc >= 0.80`, `Schema >= 0.99` | **Acc 1.0000, Schema 1.0000, Fallback 80/80, Avg 39.24 ms** |
| **Agent Eval (Live LLM: `openai/gpt-oss-20b`)** (`evals/agent_eval.py`) | 80 items (seed=2026, noise=0.25, no `discrepancy_type` hint) | `Acc >= 0.80`, `Fallback = 0` | **Acc 0.9125, Schema 1.0000, Fallback 0/80, Avg 3264.68 ms, 1535.5 tok/item** |

<details>
<summary>Matcher Eval Per-Class Breakdown (1574 items, seed=2026, noise=0.25)</summary>

| Class | Precision | Recall | F1 | Support |
| :--- | :---: | :---: | :---: | :---: |
| `candidate_match` | 1.000 | 1.000 | 1.000 | 105 |
| `duplicate` | 1.000 | 1.000 | 1.000 | 30 |
| `matched` | 1.000 | 1.000 | 1.000 | 1059 |
| `matched_with_tolerance` | 1.000 | 1.000 | 1.000 | 82 |
| `missing_in_2b` | 1.000 | 1.000 | 1.000 | 119 |
| `missing_in_books` | 1.000 | 1.000 | 1.000 | 37 |
| `period_mismatch` | 1.000 | 1.000 | 1.000 | 30 |
| `probable_gstin_typo` | 1.000 | 1.000 | 1.000 | 67 |
| `tax_split_mismatch` | 1.000 | 1.000 | 1.000 | 45 |

</details>

> **Limitations:** All matching and agent evaluations run on synthetic datasets rather than production taxpayer filings, with strict dev/held-out separation: matcher logic was developed on `seed=42` and evaluated on held-out `seed=2026` (`noise_level=0.25`), while `RAG_MIN_SIMILARITY=0.50` was calibrated on `data_gen/kb_seed/rag_dev_questions.json` and evaluated on held-out `data_gen/kb_seed/rag_test_questions.json`. Combined errors (simultaneous GSTIN typo and invoice format variation, or near-tolerance differences above Rs 5.00) surface as low-confidence **Needs Review** items requiring human confirmation, and GST-adjacent out-of-corpus queries can pass cosine retrieval before being refused during generation. Live LLM agent calls are persistently cached per item in `evals/results/agent_llm_cache.json` across free-tier daily caps so all 80 held-out items complete without repeating calls.
<!-- EVAL_RESULTS_END -->

---

## Production Deployment Notes
- **Frontend (`apps/web`)**: Deploy on **Vercel** with `NEXT_PUBLIC_API_URL` pointing to your API origin.
- **Database & Cache**: Use managed PostgreSQL with `pgvector` (**Supabase** or **Neon**) and managed Redis (**Upstash**, **Render**, or **Railway**). Set `DATABASE_URL`, `SYNC_DATABASE_URL`, `REDIS_URL`, `ENVIRONMENT=production`, and a random 32+ char `JWT_SECRET_KEY`.
- **Migrations**: Run `PYTHONPATH=apps/api:. alembic -c apps/api/app/db/alembic.ini upgrade head` before booting `api` and `worker`.
