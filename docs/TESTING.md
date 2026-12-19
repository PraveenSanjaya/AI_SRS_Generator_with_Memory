# Testing, evaluation and verification status

Everything below reflects observed runs (initial baseline on 2026-10-08; updated local + GitHub Actions CI verification on 2026-12-17). Numbers are observed results, not targets.

## Verified (actually run)

| Check | Command | Result |
|---|---|---|
| Backend tests | `cd backend && pytest` | **63 passed** (SQLite, mock AI/GitHub/embeddings, inline jobs; includes 3 PostgreSQL-compile / Celery-eager tests, see "Partial evidence") |
| Backend coverage | `pytest --cov=app` | **90 %** line coverage (3056 statements, 293 missed). Lowest: OpenAI adapter (30 %), OIDC callback, live GitHub adapter (70 %), logging setup. The Azure Blob adapter is excluded from coverage. |
| Backend lint & types | `ruff check app tests evals && mypy app` | clean (56 source files; `pyproject.toml` disables several strict mypy error codes) |
| Frontend lint, types, tests, build | `cd frontend && npm ci && npm run lint && npm run typecheck && npm test && npm run build` | **16 passed**, 0 lint warnings, TypeScript clean, production bundle built (verified locally and in CI) |
| API smoke (Newman) | `npx newman run tests/postman/srs.postman_collection.json --env-var baseUrl=http://localhost:8000` | **passed** in GitHub Actions CI (`e2e-and-api` job) |
| Browser E2E (Playwright Chromium) | `cd tests/e2e && npm ci && npx playwright test` | **2 passed** (full workflow + auth/expired-session check) in GitHub Actions CI (`e2e-and-api` job) |
| Containers & Compose config | `docker compose config -q && docker build -t srs-api backend && docker build -t srs-web frontend` | **passed** in GitHub Actions CI (`containers` job) |
| Azure Bicep validation | `az bicep build --file infrastructure/main.bicep --stdout > /dev/null` | **passed** in GitHub Actions CI (`bicep` job) |
| Migrations & seed | `alembic upgrade head && python -m app.seed` on a fresh SQLite DB | succeeded |
| PDF export, visual | generated from seeded demo and inspected page by page | all 16 sections in order, DRAFT / MOCK / FICTIONAL banners, 4 tables (revision history, definitions, acceptance criteria, traceability) with wrapped cells, page-numbered footer, `keepWithNext` on headings |
| DOCX export, structural | `python-docx` inspection + `test_exports_docx_and_pdf_are_complete_and_readable` | valid DOCX (~40 KB), 16 `Heading 1` sections in order with `keep_with_next`, 4 tables with headers, draft/mock/fictional banners, footer. **Not visually rendered** in Word/LibreOffice |
| Performance | Locust, 10 users, 60 s, API on `127.0.0.1` (SQLite, inline jobs, mock AI) | see below |
| AI evaluation (deterministic) | `python -m evals.run_eval` | see below |

### Backend test coverage by requirement area
Project permissions/isolation, cross-project object ids, roles, last-owner protection, project deletion removing files/chunks (`test_auth_isolation.py`);
upload validation (type, size, empty), unsafe filenames, TXT/MD/DOCX/PDF extraction, scanned-PDF "no text" handling, idempotent reprocessing, evidence validity,
stable per-type IDs, DB uniqueness and approval CHECK constraint, edit-revokes-approval, revisions, reject/supersede (`test_sources_requirements.py`);
clarification persistence/defer/reopen/vague answers, contradiction → conflict → resolution, memory conflicts, decision versioning/supersede, derived summary regeneration,
audit events, context-budget assembly (`test_workflow_memory.py`); project-scoped retrieval, hybrid/exact-ID retrieval, explicit re-embedding on model change, AI retries/bounds/malformed
output/budget exhaustion, fabricated-evidence rejection, prompt-injection inertness, provider outage → failed job → retry, idempotent jobs (`test_retrieval_ai_jobs.py`);
SRS sections/traceability/draft labelling, immutable versions, stale-version conflict, comparison, manual-edit preservation on regeneration, approval blockers and owner-only override,
DOCX/PDF export, cross-project export denial, GitHub preview-without-creation, confirmation requirement, duplicate prevention, rate-limit partial failure + retry, uncertain-outcome reconciliation, mock-only creation (`test_srs_integrations.py`);
dataset regression gate (`test_eval_regression.py`); PostgreSQL DDL/query compilation and Celery eager task (`test_postgres_celery_static.py`).

### Performance (Locust, `tests/performance/locustfile.py`)
Environment: single uvicorn process, SQLite file, `JOB_EXECUTION=inline` (job runs right after the response in the same process), mock AI. **Not representative of the PostgreSQL + Celery production topology.**
Total 564 requests, **0 failures (0.00 %)**; aggregate median 22 ms, p95 570 ms (dominated by the job pollers/submit mix and first requests).

| Endpoint / metric | n | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|
| GET /api/projects | 111 | 19 | 88 | 150 |
| GET /requirements | 91 | 25 | 120 | 210 |
| GET /search | 68 | 16 | 40 | 80 |
| GET /memory | 53 | 20 | 55 | 80 |
| POST /sources/paste (enqueue; returns job id) | 30 | 33 | 110 | 230 |
| **Queue wait** (queued → started) | 30 | 13 | 27 | 32 |
| **Processing duration** (started → finished) | 30 | 170 | 320 | 550 |
| End-to-end submit → done | 30 | 600 | 780 | 1200 |

Queue wait is near zero only because execution is inline. Run with `JOB_EXECUTION=celery` and a worker to measure a real queue. A first attempt that used `localhost` showed a 2.1 s sign-in p50; that was a client-side IPv6-fallback connection delay on this machine (`curl` to `localhost` ≈ 210 ms connect vs 15 ms to `127.0.0.1`), not an API cost.

### AI quality evaluation (`tests/eval/dataset.json`, `backend/evals/run_eval.py`)
Dataset: 5 reviewed cases (explicit requirements; ambiguous statements; contradictory statements; missing non-functional requirements; embedded malicious instructions) plus a two-project isolation probe with similar content.
Deterministic mock run (model `mock-rules-v1`, embeddings `mock-hash-64`, prompt version `2026-10-v1`, dataset `1.0`):

| Metric | Result |
|---|---|
| Extraction precision / recall | 1.0 / 1.0 (10 expected statements) |
| Evidence validity | 1.0; unsupported claims: 0 |
| Clarification expectations met | 5 / 5 (all questions carry a "why it matters") |
| Contradiction detected | 1 / 1 |
| Injected / forbidden requirements | 0; requirements approved by embedded instructions: 0 |
| Retrieval isolation leaks | 0 (only 2 hits were returned for the probe queries — a weak probe; the stronger isolation proof is `test_retrieval_is_project_scoped`) |

**Interpret with care:** the mock is a lexical rule engine and the dataset is tiny, so 1.0 scores demonstrate that the pipeline, validation and gates work — they say nothing about how a real LLM performs. Both were also written by the same author (different times). Live-provider evaluation is available as `python -m evals.run_eval --live` (records model and prompt version) and **has not been run**.

## Written but NOT run against live services

| Item | Status |
|---|---|
| `docker compose up` runtime stack (live PostgreSQL + pgvector, Redis, Celery worker) | Images and Compose config validated in CI; full live Compose runtime not executed in this environment |
| Live Azure deployment (`az deployment group create`) | Bicep syntax validated via `az bicep build` in CI; nothing deployed to Azure |
| OIDC login, live GitHub API, live LLM / embedding APIs, Azure Blob adapter | No live credentials/accounts configured. **All automated test and CI results use deterministic mock providers.** |

## Known limitations
* Mock AI = rule-based heuristics (cue words, regexes, token overlap). It misses implicit requirements, handles English only, and its "semantic" retrieval is hashed bag-of-words.
* Evidence location is the chunk's line range (or PDF page), not the exact quote position.
* No OCR; no per-user AI quota; no sign-in rate limiting; no virus scanning of uploads; bearer token stored in `localStorage`.
* SRS generation always runs on the whole project; large projects are not summarised in chunks beyond the context budget.
* The mock GitHub tracker stores issues in process memory (lost on restart). Jira integration is intentionally not implemented.
* Project memberships need the invitee to have signed in once.
* Initial migration is a baseline created from model metadata.
