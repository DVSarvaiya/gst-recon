# GST Invoice Reconciliation Platform

A multi-tenant web application that ingests a client's purchase register and GSTR-2B, reconciles them deterministically across a 6-stage matching pipeline, explains flagged mismatches using a LangGraph AI agent team with RAG citations, and keeps the accountant in control via human-in-the-loop approval gates.

> **Disclaimer:** This project is built on synthetic data for educational and engineering demonstration purposes. The knowledge base and rule explanations are reference material, not legal or tax advice.

---

## Architecture

**Flow:** `Upload -> Normalize -> Match -> Flag -> Explain (AI) -> Approve -> Export`

- **Frontend (`apps/web`)**: Next.js (App Router), TypeScript, Tailwind CSS, TanStack Table, Recharts.
- **API & Workers (`apps/api`)**: FastAPI, SQLAlchemy, Alembic, Pydantic, Celery/RQ + Redis, SSE streaming.
- **Database**: PostgreSQL + `pgvector` (relational data, rule-document embeddings, LangGraph checkpoints).
- **Matching Engine (`apps/api/app/matching`)**: Deterministic 6-stage pipeline (`exact -> tolerance -> fuzzy_invoice -> fuzzy_gstin -> tax_split -> leftovers`).
- **AI Orchestrator (`apps/api/app/ai`)**: LangGraph supervisor + 3 read-only specialist agents (`Investigator`, `Policy (RAG)`, `Communicator`) with `interrupt()` human approval gate.
- **Data & Evals (`data_gen`, `evals`)**: Synthetic generator (~1,500 invoices across 40 suppliers with 8 injected error types) + matcher, RAG, and agent evaluation harnesses.

---

## Quick Start (Docker Compose)

1. Copy environment variables:
   ```bash
   cp .env.example .env
   ```
2. Start all services (Postgres+pgvector, Redis, FastAPI, Worker, Next.js):
   ```bash
   docker compose up --build
   ```
3. Open the app:
   - Web UI: `http://localhost:3000`
   - API Docs (Swagger): `http://localhost:8000/docs`

---

## Local Development (Without Docker)

### Backend
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r apps/api/requirements.txt
export PYTHONPATH=apps/api:.
pytest apps/api/tests -v
```

### Synthetic Data & Evaluations
```bash
export PYTHONPATH=apps/api:.
python -m data_gen.generate --out data_gen/output
python -m evals.matcher_eval --min-f1 0.97
python -m evals.rag_eval --min-hit-rate 0.90
python -m evals.agent_eval --min-accuracy 0.85
```

### Frontend
```bash
cd apps/web
npm install
npm run dev
```

---

## Evaluation Benchmarks (Targets)

| Area | Metric | Target | Script |
| :--- | :--- | :--- | :--- |
| Matcher | Overall F1 across 6 stages | `>= 0.97` | `evals/matcher_eval.py` |
| Agent | Root-cause accuracy | `>= 85%` | `evals/agent_eval.py` |
| Agent | Schema-valid outputs & latency | `>= 99%`, `< 8s` | `evals/agent_eval.py` |
| RAG | Hit-rate@4 & faithfulness | `>= 90%` | `evals/rag_eval.py` |

*(Update this table with measured CI outputs as you iterate.)*

---

## Project Structure

```text
gst-recon/
├── apps/
│   ├── web/                 # Next.js App Router UI
│   └── api/
│       ├── app/
│       │   ├── core/        # Config, JWT auth, tenant isolation, rate limits
│       │   ├── db/          # SQLAlchemy models, Alembic migrations, demo seeder
│       │   ├── ingestion/   # GSTIN checksum, normalizers, CSV/Excel/GSTR-2B parsers
│       │   ├── matching/    # 6-stage deterministic matcher & scoring
│       │   ├── ai/          # LangGraph workflows, agents, read-only tools, RAG
│       │   └── routers/     # FastAPI REST & SSE endpoints
│       └── tests/           # Unit & integration tests
├── data_gen/                # Synthetic invoice generator + seed GST/SOP docs
├── evals/                   # Matcher, agent, and RAG eval scripts
├── docker-compose.yml
└── .github/workflows/ci.yml
```
