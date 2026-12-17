# AI SRS Generator with Memory

Turns messy meeting transcripts, client notes and product ideas into a traceable **Software Requirements Specification (SRS)**.
It remembers project context across sessions, asks clarification questions, tracks decisions and changes, and links every
extracted requirement to the source text it came from.

> **Mock mode.** By default the app runs with a **deterministic MOCK AI provider** (a rule-based engine, *not* a language model)
> and an **in-memory MOCK GitHub integration**. The UI shows a "MOCK AI MODE" banner. No paid account is needed. See
> [Real providers](#real-providers) to switch to an LLM.
>
> **Demo data is fictional.** The "Table Talk Reservations" demo project describes an imaginary restaurant.

## What it does

| Area | Behaviour |
|---|---|
| Sources | Paste text or upload TXT / Markdown / DOCX / text-based PDF (5 MB limit). Scanned PDFs are **not** OCR'd; you get a clear "no extractable text" message. Processing runs as a background job with status, retry and source preview. |
| Requirements | Candidate requirements with stable IDs (`FR-001`, `NFR-001`, `IR-`, `DR-`, `CON-`), evidence quotes + source locations, revision history, approve / reject / supersede. Editing an approved requirement revokes its approval. AI suggestions are labelled and never auto-approved. |
| Conflicts | Duplicates and contradictions (also against approved decisions) become **reviewable conflicts**; nothing is silently overwritten. Approval is blocked while a conflict is open. |
| Clarifications | Focused questions with *why it matters*, linked to requirements; answers persist, can be deferred, and become approved decisions + acceptance criteria. |
| Memory | Conversation messages, structured decisions (versioned, superseded ones preserved), derived memory summary, semantic + keyword + exact-ID retrieval, budgeted context assembly. |
| SRS | 16-section document generated from a **persisted snapshot**; immutable versions; section editing; comparison; manual edits are never silently replaced on regeneration; approval gating with a recorded owner override; DOCX + PDF export. |
| Integrations | GitHub issue **preview**, explicit confirmation, duplicate prevention, rate-limit / partial-failure / uncertain-outcome reconciliation. |

## Quick start (no Docker, no paid accounts) — Windows / macOS / Linux

Requirements: Python 3.12+, Node 20+ (Node only for the web UI).

```bash
# 1. backend
cd backend
python -m venv .venv
.venv/Scripts/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1   | macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL=sqlite:///./dev.db     # PowerShell: $env:DATABASE_URL="sqlite:///./dev.db"
alembic upgrade head                        # create schema
python -m app.seed                          # fictional demo project for demo@example.com
uvicorn app.main:app --port 8000            # API + OpenAPI docs at http://localhost:8000/docs

# 2. web UI (new terminal)
cd frontend
npm install
npm run dev                                 # http://localhost:5173  (proxies /api to :8000)
```

Sign in with any email (e.g. `demo@example.com`, the owner of the seeded demo project) — local sign-in has no password and
is **refused when `APP_ENV=production`**.

## Docker Compose (frontend, API, worker, PostgreSQL + pgvector, Redis)

```bash
cp .env.example .env        # optional; compose already defaults to mock providers
docker compose up --build
# web:  http://localhost:8080      api: http://localhost:8000/docs
docker compose exec api python -m app.seed       # optional demo data
```

Health checks, persistent volumes (`pgdata`, `redisdata`, `files`) and automatic migrations (`alembic upgrade head` on API start)
are configured. With `JOB_EXECUTION=celery` the API only enqueues; the `worker` service runs jobs.

## Demo walk-through (mock providers)

1. Sign in as `demo@example.com` → open **Table Talk Reservations (FICTIONAL DEMO)**.
2. **Requirements**: four requirements are already approved; `FR-006` ("make the cancellation deadline 1 hour…") is flagged and a
   **Conflicts to review** panel shows a contradiction with `FR-004` / decision `DEC-001` (2 hours). Resolve it ("Keep left").
3. **Clarifications**: the "measurable target for *fast*" question is open (a non-functional requirement needing a number). Answer it.
4. **Memory & decisions**: `DEC-001` — cancellation deadline 2 hours — recorded from the clarification answer.
5. **SRS versions** → *Generate SRS draft* → edit a section → *Save as new version* → *Compare* → *Export DOCX / PDF*.
6. **Integrations** → validate `acme/demo` → select approved requirements → *Preview* → tick the confirmation → *Create issues* (mock; nothing leaves the machine).

## Configuration (environment variables)

See [`.env.example`](.env.example) for the full annotated list. The important ones:

| Variable | Purpose | Default |
|---|---|---|
| `APP_ENV` | `development` / `test` / `production`. Production **refuses** `AUTH_MODE=local`, a dev `JWT_SECRET`, and wildcard CORS. | `development` |
| `DATABASE_URL` | SQLAlchemy URL. PostgreSQL (with pgvector) in Compose/production; SQLite for quick local runs and tests. | `sqlite:///./dev.db` |
| `REDIS_URL`, `JOB_EXECUTION` | `celery` → Redis + worker; `inline` → run jobs inside the API process. | `inline` |
| `AUTH_MODE`, `JWT_SECRET`, `OIDC_*` | `local` (dev only) or `oidc` (server-side code exchange + id_token validation). | `local` |
| `AI_PROVIDER`, `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL` | `mock` or `openai` (any OpenAI-compatible endpoint). | `mock` |
| `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DIM` | Embedding model identity is stored with every vector. | `mock`, `mock-hash-64`, `64` |
| `AI_DAILY_CALL_LIMIT`, `AI_MAX_RETRIES`, `CONTEXT_BUDGET_CHARS` | Usage cap per project per day, bounded retries, context budget. | `500`, `2`, `12000` |
| `STORAGE_BACKEND`, `STORAGE_LOCAL_DIR`, `AZURE_STORAGE_*` | `local` filesystem or `azure` Blob Storage. | `local` |
| `GITHUB_MODE`, `GITHUB_TOKEN` | `mock` (default) or `live`. Tokens are server-side only. | `mock` |
| `CORS_ORIGINS` | Comma-separated explicit origins. | `http://localhost:5173` |

### Real providers

```bash
AI_PROVIDER=openai  AI_API_KEY=...  AI_MODEL=<model>  EMBEDDING_PROVIDER=openai  EMBEDDING_MODEL=<embedding model>  EMBEDDING_DIM=<its dimension>
```

After changing the embedding model, run **re-embedding** (`POST /api/projects/{id}/reembed`): vectors from different models are never
mixed — retrieval only considers chunks embedded with the *current* model. Live providers have **not been exercised** in this
repository's automated tests (see [docs/TESTING.md](docs/TESTING.md)).

## Tests and checks

```bash
cd backend  && pytest --cov=app && ruff check app tests evals && mypy app
cd backend  && python -m evals.run_eval                  # AI quality evaluation (deterministic mock)
cd frontend && npm test && npm run lint && npm run typecheck && npm run build
cd tests/e2e && npm install && npx playwright install chromium && npx playwright test   # needs API :8000 + UI :5173
newman run tests/postman/srs.postman_collection.json --env-var baseUrl=http://localhost:8000
locust -f tests/performance/locustfile.py --host http://localhost:8000
```

Actual results and known gaps are recorded in [docs/TESTING.md](docs/TESTING.md).

## Repository layout

```
backend/app/{api,services,ai,memory,documents,exports,integrations,storage,tasks}   FastAPI modular monolith + Celery worker
backend/alembic/                 migrations          backend/tests/  pytest        backend/evals/  AI quality evaluation
frontend/                        React + TypeScript + Vite + Tailwind (+ Vitest tests)
tests/{e2e,postman,performance,eval}   Playwright, Newman collection, Locust, reviewed evaluation dataset
infrastructure/                  Azure Container Apps Bicep (prepared, not deployed)
docs/                            architecture, security, deployment, testing
.github/workflows/ci.yml         lint, types, tests, build, container + bicep validation
```

More: [architecture](docs/ARCHITECTURE.md) · [security & data handling](docs/SECURITY.md) · [Azure deployment](docs/DEPLOYMENT.md) · [testing](docs/TESTING.md).

## Limitations

See [docs/TESTING.md → Known limitations](docs/TESTING.md#known-limitations). The most important: the mock AI is a rule engine;
OIDC and live GitHub/LLM paths are implemented but unverified against real services; no OCR; Jira integration is intentionally not built yet.
