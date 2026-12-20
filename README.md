# GST Invoice Reconciliation Platform

A multi-tenant web application that ingests a client's purchase register and GSTR-2B, reconciles them deterministically across a 6-stage matching pipeline, explains flagged mismatches using a LangGraph AI agent team with RAG citations, and keeps the accountant in control via human-in-the-loop approval gates.

> **Disclaimer:** This project is built on synthetic data for educational and engineering demonstration purposes. The knowledge base and rule explanations are reference material, not legal or tax advice.

---

## Current Status & Implemented Features

### 1. Deterministic Ingestion & Matching (`apps/api/app/ingestion`, `apps/api/app/matching`)
- **GSTIN Validator:** 15-character structure, valid state codes, and mod-36 checksum validation.
- **Normalization:** Canonicalizes invoice numbers (e.g., `INV/0042`, `INV-42`, and `42` align while preserving custom prefixes), parses multi-format dates and formatted currency amounts, and masks PAN-like tokens before LLM prompts.
- **Parsers & Templates:** CSV/XLSX purchase registers with reusable per-tenant column mapping templates (`mapping_templates`) and GST portal-style GSTR-2B JSON (`data.docdata.b2b`).
- **6-Stage One-to-One Matching Engine:** `exact -> tolerance -> tax_split -> period_check -> fuzzy_invoice (rapidfuzz) -> fuzzy_gstin -> leftovers (missing_in_2b, missing_in_books, duplicate)`. Low-confidence fuzzy pairs route to **Needs Review**.

### 2. Multi-Tenant Auth, RBAC & Database (`apps/api/app/core`, `apps/api/app/db`)
- **Roles:** `admin`, `accountant`, and `viewer` enforced in FastAPI (`require_roles`) and reflected in the UI with read-only permission notices (`RoleNotice`).
- **Tenant Isolation:** Every tenant table carries `tenant_id`, enforced via a central `TenantContext` dependency (`tenant.py`), and vector/SOP searches filter by `(tenant_id IS NULL OR tenant_id = :tenant_id)`.
- **PostgreSQL + `pgvector`:** Stores relational tables, `1536`-dim document chunk embeddings (`kb_documents`, `kb_chunks`), audit logs (`agent_runs`, `decisions`), and persisted assistant conversations (`chat_sessions`, `chat_messages`).
- **Demo Seeder:** Automatically seeds **Apex Trading Co (Demo)** with 3 personas, Tally mapping template, public GST rules, client SOPs, 18 suppliers, and a 240-invoice period (`2026-10`) on first startup.

### 3. LangGraph AI Agents & Assistant (`apps/api/app/ai`)
- **Provider-Agnostic LLM Client (`llm.py`):** Works with any OpenAI-compatible provider via `.env` (`groq`, `gemini`, `openrouter`, `ollama`, `openai`), with **Groq free tier** (`openai/gpt-oss-120b`) configured by default and zero-cost deterministic local embeddings (`EMBEDDING_PROVIDER=local`) for RAG.
- **Per-Discrepancy Workflow (`graph.py`):** Rule-based Supervisor + read-only `Investigator` (Pydantic `Diagnosis` with JSON fallback), `Policy (RAG)`, and `Communicator` (editable supplier email/internal note — never auto-sent), pausing at `human_review` via LangGraph `interrupt()` and resuming from `POST /items/{id}/decision`.
- **Reconciliation Assistant (`chat_graph.py`, `routers/assistant.py`):**
  - **Two Modes:** `Client Data & SOPs` (reconciliation stats, vendor filing status, client SOPs) vs `GST Rules & Regulations` (public GST rules/circulars only), selectable beside **Send**.
  - **Guardrails:** Rejects numbers, greetings, and random gibberish without fake suggestions; blocks abusive/offensive prompts; attaches `Related items` links only when matched to the query.
  - **Persistent History & Retention:** Saves sessions and messages per `(tenant_id, user_id)` in PostgreSQL, restores active chat on page refresh, supports single-chat deletion via a native `<dialog>` confirmation modal, and auto-purges chats on a configurable schedule (`7`, `30` [default 1 month], `90`, `365` days, or `Never`).

### 4. Web App (`apps/web`)
- Next.js 15 (App Router), TypeScript, Tailwind CSS v4 (full Light/Dark theme support), TanStack Table, and Recharts.
- **Screens:** Login & Demo Personas (`/login`), Dashboard (`/`), Upload Wizard (`/upload`), Review Queue with keyboard `j`/`k`/`Enter` navigation & bulk approve (`/review`), Invoice Detail with side-by-side diff highlighting & SSE AI panel (`/items/[id]`), Needs Review (`/needs-review`), Vendor Compliance (`/vendors`), Assistant (`/assistant`), Knowledge Base (`/knowledge`), and Excel/PDF Reports (`/reports`).

---

## Architecture

**Flow:** `Upload -> Normalize -> Match -> Flag -> Explain (AI) -> Approve -> Export`

- **Services in `docker-compose.yml`:**
  - `web`: Next.js frontend (`http://localhost:3000`)
  - `api`: FastAPI + SSE server (`http://localhost:8000`, Swagger at `/docs`)
  - `worker`: RQ background worker (`app.worker`)
  - `db`: PostgreSQL 16 + `pgvector` (`localhost:5432`)
  - `redis`: Redis 7 (`localhost:6379`)
  - `adminer`: Browser DB viewer (`http://localhost:8080`)

---

## Quick Start (Docker Compose)

1. Copy environment variables and add your free Groq API key (optional — deterministic fallback works even without a key):
   ```bash
   cp .env.example .env
   ```
   Example Groq settings in `.env`:
   ```dotenv
   LLM_PROVIDER=groq
   LLM_API_KEY=gsk_your_key_here
   LLM_BASE_URL=https://api.groq.com/openai/v1
   LLM_MODEL=openai/gpt-oss-120b
   EMBEDDING_PROVIDER=local
   ```
2. Start all services:
   ```bash
   docker compose up --build
   ```
3. Open the app:
   - **Web UI:** `http://localhost:3000`
   - **API Docs:** `http://localhost:8000/docs`
   - **Adminer DB UI:** `http://localhost:8080` (`System: PostgreSQL`, `Server: db`, `User: postgres`, `Password: postgres`, `DB: gst_recon`)

### Demo Accounts (Password: `demo1234`)
- `meera@apextrading.in` — **Accountant** (uploads, AI analysis, decisions, SOP upload)
- `shah@apextrading.in` — **Viewer** (read-only dashboards, reports, assistant)
- `admin@apextrading.in` — **Admin** (full access including deleting client SOPs)

### Day-to-Day Docker Workflow
- **Frontend edits (`apps/web/src/**`)**: Hot-reload automatically (`npm run dev`).
- **Backend edits (`apps/api/**`)**: Run `docker compose restart api worker`.
- **`.env` edits**: Run `docker compose up -d`.
- **`requirements.txt` / `package.json` / `Dockerfile` edits**: Run `docker compose up --build`.

---

## Local Development, Synthetic Data & Evaluations

### Backend Tests
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r apps/api/requirements.txt
PYTHONPATH=apps/api:. pytest apps/api/tests -v
```

### Synthetic Data & Eval Scripts
```bash
PYTHONPATH=apps/api:. python -m data_gen.generate --out data_gen/output
PYTHONPATH=apps/api:. python -m evals.matcher_eval --min-f1 0.97
PYTHONPATH=apps/api:. python -m evals.rag_eval --min-hit-rate 0.90
PYTHONPATH=apps/api:. python -m evals.agent_eval --min-accuracy 0.85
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

Latest verified local runs:

| Suite | Scope | Target | Measured Result |
| :--- | :--- | :--- | :--- |
| **Unit Tests** (`pytest apps/api/tests`) | GSTIN, normalizers, 6-stage matcher, RAG isolation, AI/chat guardrails | All passing | **21 / 21 passed** |
| **Matcher Eval** (`evals/matcher_eval.py`) | 1,530 labelled items across 8 injected error types | `F1 >= 0.97` | **Precision 1.0000, Recall 1.0000, F1 1.0000** |
| **RAG Eval** (`evals/rag_eval.py`) | 30 GST rules & client SOP questions | `Hit-rate@4 >= 0.90` | **Hit-rate@4 1.0000 (30/30), Faithfulness 1.0000** |
| **Agent Eval** (`evals/agent_eval.py`) | 80 flagged discrepancies *(deterministic offline baseline)* | `Accuracy >= 0.85`, `Schema >= 0.99` | **Accuracy 1.0000, Schema 1.0000, Avg 18.22 ms** |
| **Frontend Build** (`apps/web`) | TypeScript, Next.js lint & production build | Clean build | **12 / 12 routes compiled** |

<details>
<summary>Matcher Eval Per-Class Breakdown (1,530 labelled items)</summary>

| Class | Precision | Recall | F1 | Support |
| :--- | :---: | :---: | :---: | :---: |
| `matched` | 1.000 | 1.000 | 1.000 | 1155 |
| `candidate_match` | 1.000 | 1.000 | 1.000 | 75 |
| `missing_in_2b` | 1.000 | 1.000 | 1.000 | 75 |
| `matched_with_tolerance` | 1.000 | 1.000 | 1.000 | 60 |
| `probable_gstin_typo` | 1.000 | 1.000 | 1.000 | 45 |
| `tax_split_mismatch` | 1.000 | 1.000 | 1.000 | 45 |
| `duplicate` | 1.000 | 1.000 | 1.000 | 30 |
| `period_mismatch` | 1.000 | 1.000 | 1.000 | 30 |
| `missing_in_books` | 1.000 | 1.000 | 1.000 | 15 |

</details>

---

## Production Deployment Notes
- **Frontend (`apps/web`)**: Deploy on **Vercel** with `NEXT_PUBLIC_API_URL` pointing to your API origin.
- **Database & Cache**: Use managed PostgreSQL with `pgvector` (**Supabase** or **Neon**) and managed Redis (**Upstash**, **Render**, or **Railway**). Set `DATABASE_URL` (`postgresql+asyncpg://...?ssl=require`), `SYNC_DATABASE_URL` (`postgresql+psycopg://...?sslmode=require`), and `ENVIRONMENT=production`.
- **Migrations**: Run Alembic before booting the API in production:
  ```bash
  PYTHONPATH=apps/api:. alembic -c apps/api/app/db/alembic.ini upgrade head
  ```

---

## Project Structure

```text
gst-recon/
├── apps/
│   ├── web/                       # Next.js 15 App Router UI
│   │   └── src/
│   │       ├── app/               # Dashboard, login, upload, review, items/[id], needs-review, vendors, assistant, knowledge, reports
│   │       ├── components/        # AppShell, StatusChip, RoleNotice
│   │       ├── hooks/             # useAuth context
│   │       └── lib/               # API fetch client & TypeScript types
│   └── api/
│       ├── app/
│       │   ├── core/              # Config, JWT/RBAC auth, TenantContext, AI rate limiter
│       │   ├── db/                # SQLAlchemy models, Alembic migrations (0001, 0002), demo seeder
│       │   ├── ingestion/         # GSTIN mod-36 validator, normalizers, CSV/XLSX/GSTR-2B parsers
│       │   ├── matching/          # 6-stage deterministic matcher & ITC risk scoring
│       │   ├── ai/                # Universal LLM factory, LangGraph workflows, agents, read-only tools, hybrid RAG
│       │   └── routers/           # Auth, templates, uploads, reconciliations/export, items/SSE, vendors, assistant/history, knowledge
│       └── tests/                 # 21 pytest unit tests
├── data_gen/                      # Synthetic invoice generator + seed GST rules, demo SOP & 30 RAG eval questions
├── evals/                         # Matcher, RAG, and agent evaluation harnesses
├── docker-compose.yml
└── .github/workflows/ci.yml
```
