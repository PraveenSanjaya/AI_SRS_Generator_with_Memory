"""PARTIAL evidence only. No PostgreSQL or Redis is needed or contacted.

* Compiles the schema and the pgvector retrieval query for the PostgreSQL dialect (catches type/DDL mistakes,
  but proves nothing about execution, extensions or index behaviour).
* Runs the Celery task in eager mode (imports app.tasks.worker, exercises the task wiring and execute_job),
  which does NOT prove broker connectivity or worker behaviour with Redis.
"""
import uuid

from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db import Base
from app.models import SourceChunk


def test_schema_compiles_for_postgresql_with_vector_column():
    dialect = postgresql.dialect()
    ddl = {t.name: str(CreateTable(t).compile(dialect=dialect)) for t in Base.metadata.sorted_tables}
    assert len(ddl) >= 25
    chunks = ddl["source_chunks"]
    assert "embedding VECTOR" in chunks.upper().replace("\n", " ") or "VECTOR" in chunks.upper()
    assert "UUID" in ddl["projects"].upper()
    assert "ck_req_approved_has_approver" in ddl["requirements"]
    for t in Base.metadata.sorted_tables:
        for ix in t.indexes:
            str(CreateIndex(ix).compile(dialect=dialect))


def test_pgvector_retrieval_query_compiles_for_postgresql():
    q = select(SourceChunk).where(SourceChunk.project_id == uuid.uuid4()).order_by(
        text("source_chunks.embedding <=> CAST(:qv AS vector)").bindparams(qv="[0.1,0.2]")).limit(40)
    sql = str(q.compile(dialect=postgresql.dialect()))
    assert "<=> CAST(" in sql and "source_chunks.project_id = %(project_id_1)s" in sql
    assert sql.index("WHERE") < sql.index("ORDER BY")  # project filter is applied before vector ordering


def test_celery_task_runs_eagerly_and_processes_a_source(api, client, owner, settings, monkeypatch):
    from app.tasks.worker import celery_app, run_job_task

    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True
    monkeypatch.setattr(settings, "job_execution", "celery")
    pid = api.project(owner)
    out = api.paste(owner, pid, "Customers must be able to book a table online.")
    assert run_job_task.name == "srs.run_job"
    job = api.job(owner, pid, out["job"]["id"])
    assert job["status"] == "succeeded", job  # dispatched through .delay() -> eager task -> execute_job
    assert api.reqs(owner, pid)
    run_job_task.delay(out["job"]["id"])  # redelivery of a finished job is a no-op
    assert len(api.reqs(owner, pid)) == 1
