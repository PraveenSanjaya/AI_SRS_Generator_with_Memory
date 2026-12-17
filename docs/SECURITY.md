# Security and data handling

## Authentication
* **Production**: `AUTH_MODE=oidc`. `/api/auth/oidc/login` redirects to the provider; `/api/auth/oidc/callback` exchanges the code **server side** and validates the `id_token` (JWKS signature, issuer, audience, expiry) before issuing an application session. *Implemented but not exercised against a real identity provider.*
* **Local development**: `AUTH_MODE=local` exposes `POST /api/auth/dev-login` (email only). `Settings` raises at start-up if `APP_ENV=production` and `AUTH_MODE=local`; the endpoint also re-checks both at request time. It cannot bypass production authorization.
* Expired and invalid tokens return `401` with code `session_expired` / `unauthorized`; the SPA shows an explanatory message.

## Authorization
Roles per project: **owner** (members, archive, delete, SRS override approval), **editor** (modify, approve, export, create issues), **viewer** (read, search, export). Enforced in the API on every project route via `ProjectAccess`; object IDs are always re-checked against the path's `project_id` (a requirement from project A is a 404 under project B). Frontend route guards are cosmetic. Tests: `backend/tests/test_auth_isolation.py`.

## Data protection
* Upload limits: size (`MAX_UPLOAD_BYTES`, bounded read), extension allow-list (txt, md, docx, pdf). Filenames are sanitised for display; **storage keys are server-generated** (`<project>/sources/<source>/<n>-<uuid><ext>`) and path-traversal guarded.
* Secrets (AI key, GitHub token, DB/Redis/Blob credentials, JWT secret) come only from environment/Key Vault. Nothing is committed (`.env` is git-ignored). Integration credentials are never stored in the database.
* Logs contain ids, counts and exception types — never document contents or secrets.
* CORS uses an explicit origin list; production rejects `*`.
* Prompt injection: see `docs/ARCHITECTURE.md`. Embedded instructions are treated as data, evidence must be verbatim, outputs are schema-validated, and the AI cannot approve or act.
* AI cost control: `AI_DAILY_CALL_LIMIT` per project per 24 h, `AI_MAX_RETRIES` bounded retries, request timeout.

## Audit
`audit_events` records project/membership changes, source additions and processing, requirement approvals/rejections/supersessions/revoked approvals, decision changes, conflict resolutions, clarification answers, SRS generation/edit/approval (with override reason and blockers), **exports**, and **integration** configuration and issue creation.

## Retention and deletion policy
* Deleting a project (owner only) **immediately and permanently** removes: sources and versions, stored files (`<project>/` prefix, including generated exports), extracted text, chunks and embeddings, requirements and revisions, clarifications, decisions, memory summaries, SRS documents/versions, jobs, integration connections and issue mappings (database cascade + storage prefix delete).
* A minimal `audit_events` row (`project.deleted`, project id, actor, name length) is retained as evidence that deletion occurred; audit rows hold no document content.
* Issues already created in GitHub are **not** deleted (external system).
* Archiving hides a project without deleting data.
* Database backups follow the platform's retention (7 days in the Bicep template) and may hold deleted data until they expire.

## Known gaps
No rate limiting on sign-in, no virus scanning of uploads, bearer token in `localStorage`, no per-user AI quotas (only per project), no encryption-at-rest configuration beyond Azure defaults. Review before exposing publicly.
