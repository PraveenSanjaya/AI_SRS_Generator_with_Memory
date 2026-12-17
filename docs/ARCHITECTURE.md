# Architecture

A **modular monolith** (FastAPI) plus one **background worker** (Celery, same image). No Kubernetes, Kafka or extra services.

```
React SPA ──/api──▶ FastAPI ──▶ PostgreSQL + pgvector
                      │ enqueue job id            ▲
                      ▼                           │
                    Redis ──▶ Celery worker ──────┘ (jobs persist all state in the DB)
                      AI / embedding / storage / GitHub / auth: interfaces with swappable adapters
```

## Backend modules (`backend/app`)

| Module | Responsibility |
|---|---|
| `config.py` | Typed settings; **production guards** (no local auth, no dev secret, no wildcard CORS). |
| `models.py` | All tables. Every project-owned row carries `project_id` (indexed, `ON DELETE CASCADE`). Unique constraints: `(project_id, display_id)`, `(project, provider, repo, requirement)` and `(provider, repo, issue_number)` for issue mappings. A CHECK constraint forbids `status='approved'` without an approver. |
| `deps.py` | `current_user`; `ProjectAccess(min_role)` loads a project only for members with ≥ the role. Non-members get **404** (no existence leak); insufficient role gets 403. |
| `api/` | Thin routers: auth, projects (+members, jobs, activity), sources, requirements (+conflicts), memory (clarifications, decisions, search, context preview), srs, integrations, system (`/health`, `/ready`, `/metrics`). |
| `services/` | Business logic: `requirements`, `conflicts`, `clarifications`, `memory`, `ingestion` (pipeline), `srs`, `issues`, `jobs`, `ids`, `audit`. |
| `ai/` | `runner.run_task` is the **single** entry point: usage cap → bounded retries → pydantic schema validation → usage log. Providers: `mock.py`, `openai_provider.py`; embeddings in `embeddings.py`. |
| `memory/` | `retrieval.py` (hybrid search) and `context.py` (budgeted context assembly). |
| `documents/` | Text extraction (TXT/MD/DOCX/PDF) and chunking with offsets + locations. |
| `exports/` | Markdown-subset parser, DOCX (python-docx) and PDF (reportlab) renderers. |
| `integrations/` | `IssueTracker` interface; GitHub REST adapter and in-memory mock. |
| `storage/` | Local filesystem (path-traversal guarded) and Azure Blob adapters. |
| `tasks/worker.py` | Celery app; the task carries only a job id. |

## Key flows

**Source processing** (`services/ingestion.py`, job `process_source`, idempotent at every stage):
store file → extract text → chunk (`SourceChunk` with offsets/location) → embed (only chunks lacking a vector for the *current* model) →
extract candidates in context-budget batches → **validate evidence** (chunk belongs to the project and the quote is verbatim; unsupported
source-statement claims are discarded and counted) → detect duplicates/contradictions → generate questions (deduplicated by `dedupe_key`) →
refresh the derived memory summary. A re-run creates no duplicates; failures mark the job/source failed with a message and can be retried.

**Memory layers**
1. *Conversation*: `messages` rows; AI requests get only the most recent `RECENT_MESSAGE_LIMIT`.
2. *Structured*: approved requirements + `decisions` (versioned via `decision_revisions`; superseded decisions stay readable). Provenance and approval state on each. An AI inference can never be created as approved.
3. *Semantic*: `source_chunks.embedding` with `embedding_model` / `embedding_dim`. Retrieval filters `project_id` and the current model **in SQL before scoring**; hybrid score = semantic cosine + keyword overlap, with exact `FR-001`-style lookups boosting evidence chunks. On PostgreSQL candidates are ordered by pgvector `<=>`.
4. *Derived summary*: `memory_summaries` keyed by a hash of the approved basis; regenerated only when it changes.
5. *Context assembly* (`memory/context.py`): priority order request → approved decisions → approved requirements → open questions/conflicts → recent messages → retrieved evidence, trimmed to `CONTEXT_BUDGET_CHARS` from the bottom up.

**Conflicts** never overwrite: a new statement contradicting an approved requirement/decision opens a `Conflict`; resolution (`keep_left` / `keep_right` / `keep_both` / `merge`+note) supersedes or rejects the loser and approves a winning proposed decision. Open conflicts block requirement approval and SRS approval.

**SRS**: `build_snapshot` freezes approved requirements (with evidence), decisions, open questions, conflicts and generation metadata; the version stores that snapshot, so output is reproducible. Versions are append-only (there is no update path for `sections`); saving edits creates version N+1 with an optimistic `base_version` check. Regeneration keeps sections flagged `manual` and attaches the new text as `regenerated`.

**Prompt-injection posture**: document text only ever appears as JSON *data* in the user message; the system preamble tells the model to ignore embedded instructions; model output can only be a schema-validated JSON document that the application interprets — the AI has no tool access, cannot approve anything and cannot call external services. Sources containing instruction-like text are flagged in the UI. Authorization is applied by the application, never by model output.

## Background jobs
`background_jobs` stores status, progress, attempts, result and error. `enqueue` reuses an identical queued/running job (idempotency key); `execute_job` is a no-op for finished jobs, so Celery re-delivery is safe (`acks_late`). `JOB_EXECUTION=inline` runs the same code in-process (FastAPI background task) for local use and tests.

## Observability
JSON logs (ids/counts/exception types only — no document text or secrets), OpenTelemetry FastAPI instrumentation (Azure Monitor exporter when `APPLICATIONINSIGHTS_CONNECTION_STRING` is set), `/metrics` (Prometheus text: request counts, latency sums, job gauges), `/health`, `/ready`.

## Design choices / assumptions
* Initial migration (`0001`) creates the schema from model metadata (and `CREATE EXTENSION vector` on PostgreSQL); all later changes must be explicit migrations.
* The `embedding` column is an un-dimensioned `vector`, so models with different dimensions coexist safely; no ANN index is created (add HNSW per dimension once the model is fixed).
* Sessions are stateless HS256 JWTs issued by the server (also after OIDC login). The SPA keeps the token in `localStorage` — simple, but exposed to XSS; an HttpOnly-cookie session would be a hardening step.
* Mock extraction is lexical; only explicit statements become `source_statement` requirements.
