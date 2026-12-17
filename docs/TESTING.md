# Testing, evaluation and verification status

Everything below was measured on one Windows 11 development machine on 2026-10-08. Numbers are observed results, not targets.

## Verified (actually run)

| Check | Command | Result |
|---|---|---|
| Backend tests | `cd backend && pytest` | **63 passed** (SQLite, mock AI/GitHub/embeddings, inline jobs; includes 3 PostgreSQL-compile / Celery-eager tests, see "Partial evidence") |
| Backend coverage | `pytest --cov=app` | **90 %** line coverage (3056 statements, 293 missed). Lowest: OpenAI adapter (30 %), OIDC callback, live GitHub adapter (70 %), logging setup. The Azure Blob adapter is excluded from coverage. |
| Lint | `ruff check app tests evals` | clean |
| Types | `mypy app` | clean — with a **lenient config** (`pyproject.toml` disables several error codes such as `arg-type`, `assignment`, `union-attr`); this is not strict typing |
| Migrations | `alembic upgrade head` on a fresh SQLite DB, then `python -m app.seed` | succeeded |
| Live API flow (real HTTP against uvicorn, seeded demo) | scripted | conflicts listed and resolved; clarification answered → `DEC-002`; memory summary updated; SRS generated (16 sections, 0 blockers); DOCX (≈40 KB) and PDF (≈9 KB) exported; second user got **404** for the project's requirements and export |
| PDF export, visual | rendered pages to PNG and inspected | 3 pages: title, DRAFT / MOCK / FICTIONAL banners, revision-history, definitions and traceability tables render with headers and wrapped cells; footer with page numbers. Known cosmetic limits: evidence location is chunk-level ("lines 1-11"), not per quote |
| DOCX export, structural | `test_exports_docx_and_pdf_are_complete_and_readable` | opens with python-docx, 16 `Heading 1` sections in order, ≥3 tables, traceability table content, draft banner. **Not visually rendered** (no Word/LibreOffice here) |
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

## npm certificate failure: diagnosis (2026-10-08)

| Finding | Evidence |
|---|---|
| Not a Windows-tool artifact: **npm and Node themselves fail** | `npm ping --fetch-retries=0` → `UNABLE_TO_VERIFY_LEAF_SIGNATURE`; plain `node https.get` → same error |
| No local misconfiguration | Node v22.19.0, npm 10.9.3; registry `https://registry.npmjs.org/`; no proxy, no `cafile`/`ca`, `strict-ssl=true`; no `NODE_*`/proxy/cert environment variables; `~/.npmrc` only sets registry and retry timings |
| Cause: **TLS inspection by a Fortinet FortiGate** on the network | `openssl s_client` shows the server sent a single certificate: `CN=npmjs.org` (SAN `*.npmjs.org`), issued by `O=Fortinet, OU=Certificate Authority, CN=FG10E0TB22901445`, valid 2026-08-24 → 2026-11-22, SHA-256 `2A:4C:EA:25:E0:23:D0:83:86:03:29:BB:16:40:16:8C:A7:F5:DA:40:D2:57:00:66:EC:45:01:66:11:F1:75:36`. Compare PyPI on the same machine: genuine GlobalSign chain (works). DNS resolver is the organization's (`*.sliitstd.local`). |
| The inspecting CA is not installed here | Searched Windows `Root`, `CA`, `AuthRoot` stores (LocalMachine and CurrentUser) for Fortinet / FG10E / SLIIT: no matches; no `.crt/.cer/.pem` files in Downloads/Desktop/Documents. |

Nothing was bypassed: no `strict-ssl=false`, no `NODE_TLS_REJECT_UNAUTHORIZED=0`, no HTTP registry, no unverified certificate installed, no alternative registry. (The `openssl s_client` call only read certificate metadata; nothing was downloaded or installed through it.)

**What is needed from you / IT:** the organization's **FortiGate CA certificate** (the one whose subject is `CN=FG10E0TB22901445`, `O=Fortinet`) in PEM format, obtained from the network/IT team (or their documented download page) — not from a web search or from this chat. Ask IT to confirm its SHA-256 fingerprint, and check that `openssl x509 -in ca.pem -noout -subject -fingerprint -sha256` matches what they publish. Then, either:

```powershell
npm config set cafile "C:/certs/fortigate-ca.pem"        # persistent, npm only (example path)
# or, per shell:  $env:NODE_EXTRA_CA_CERTS="C:/certs/fortigate-ca.pem"
npm ping                                                      # must print PONG before installing
```
(If IT instead exempts `registry.npmjs.org` from SSL inspection, no configuration is needed.) Note: the inspected certificate expires 2026-11-22; the CA itself is what you need to trust, not this leaf.

## Partial evidence only (not proof)

| Path | What was done | What it does NOT prove |
|---|---|---|
| PostgreSQL + pgvector | `test_postgres_celery_static.py` compiles all 25+ tables and indexes with the PostgreSQL dialect (`VECTOR` column, UUID, CHECK constraint) and compiles the `<=>` retrieval query, asserting the project filter precedes vector ordering | Nothing was executed on PostgreSQL: no `CREATE EXTENSION vector`, no inserts, no similarity ordering, no migration run, no timing. A real-PG run is still required |
| Celery | Same file imports `app.tasks.worker`, runs `run_job_task` in **eager** mode through the real `dispatch()` → `.delay()` path, and checks that redelivery of a finished job is a no-op | No Redis broker, no worker process, no acks-late/redelivery behaviour, no concurrency |

Availability check: Docker daemon not running (Desktop not installed); no `psql`/`postgres`/`redis-server`; ports 5432/6379 have no listener; WSL has only the `docker-desktop` helper distro; `pgserver` (embedded Postgres wheels) has no distribution for this Windows/Python 3.13 combination.

## Written but NOT run (blocked or unavailable here)

| Item | Status |
|---|---|
| Frontend `npm ci`/`npm install`, ESLint, `tsc`, Vitest (`frontend/src/test/components.test.tsx`), production build | **Blocked** by the certificate issue above. The React code has never been compiled or executed; expect some type/lint fixes on first build. No `package-lock.json` exists yet (it will be created by the first successful `npm install` and should then be committed so CI `npm ci` works) |
| Playwright E2E (`tests/e2e/specs/demo-flow.spec.ts`) | Blocked (needs frontend + `npm install` + browser download). Same flow is verified at API level only |
| Newman (`tests/postman/srs.postman_collection.json`) | Blocked (needs npm). Run from the repo root: `npx newman run tests/postman/srs.postman_collection.json --env-var baseUrl=http://127.0.0.1:8000` with the API started per the README (fresh or seeded DB, mock config) |
| `docker compose up`, image builds, Compose health checks, Redis, Celery worker with Redis, real PostgreSQL + pgvector | Unavailable (see above) |
| `az bicep build` / deployment | Azure CLI not installed; nothing deployed |
| OIDC login, live GitHub API, live LLM / embedding APIs, Azure Blob adapter | No credentials/accounts. **All results in this document are mock-provider results; no live-provider result exists.** |

### Commands to run once registry access works
```powershell
cd frontend; npm install; npm run lint; npm run typecheck; npm test; npm run build
# backend (separate terminal, repo/backend, venv active)
$env:DATABASE_URL="sqlite:///./dev.db"; alembic upgrade head; python -m app.seed; uvicorn app.main:app --port 8000
# frontend dev server:  cd frontend; npm run dev
cd tests/e2e; npm install; npx playwright install chromium; npx playwright test
cd ../..; npx newman run tests/postman/srs.postman_collection.json --env-var baseUrl=http://127.0.0.1:8000
# with Docker available:  docker compose up --build   (then rerun Playwright with E2E_BASE_URL=http://localhost:8080)
```

## Known limitations
* Mock AI = rule-based heuristics (cue words, regexes, token overlap). It misses implicit requirements, handles English only, and its "semantic" retrieval is hashed bag-of-words.
* Evidence location is the chunk's line range (or PDF page), not the exact quote position.
* No OCR; no per-user AI quota; no sign-in rate limiting; no virus scanning of uploads; bearer token stored in `localStorage`.
* SRS generation always runs on the whole project; large projects are not summarised in chunks beyond the context budget.
* The mock GitHub tracker stores issues in process memory (lost on restart). Jira integration is intentionally not implemented.
* Project memberships need the invitee to have signed in once.
* Initial migration is a baseline created from model metadata.
