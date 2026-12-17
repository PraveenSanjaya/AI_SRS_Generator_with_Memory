"""GitHub issue preview and confirmed creation with duplicate prevention and reconciliation."""
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.runner import run_task
from app.errors import BadRequest, Conflict
from app.integrations.github import (
    CreatedIssue,
    IssueTracker,
    TrackerError,
    TrackerRateLimited,
    TrackerUncertain,
)
from app.models import (
    ExternalIssueMapping,
    IntegrationConnection,
    Project,
    Requirement,
    Source,
    SourceChunk,
)
from app.services.audit import audit


def marker(project_id: uuid.UUID, req_id: uuid.UUID) -> str:
    return f"<!-- srs-req:{project_id}:{req_id} -->"


def _requirements(db: Session, project_id: uuid.UUID, ids: list[uuid.UUID]) -> list[Requirement]:
    if not ids:
        raise BadRequest("Select at least one approved requirement")
    reqs = list(db.scalars(select(Requirement).where(Requirement.project_id == project_id, Requirement.id.in_(ids))
                           .order_by(Requirement.display_id)))
    if len(reqs) != len(set(ids)):
        raise BadRequest("One or more requirements do not belong to this project")
    bad = [r.display_id for r in reqs if r.status != "approved"]
    if bad:
        raise BadRequest(f"Only approved requirements can become issues (not approved: {', '.join(bad)})")
    return reqs


def draft(db: Session, project: Project, r: Requirement) -> dict:
    ev = []
    for e in r.evidence:
        ch = db.get(SourceChunk, e.chunk_id)
        src = db.get(Source, ch.source_id) if ch else None
        if ch and src:
            ev.append({"source_title": src.title, "location": ch.location, "quote": e.quote})
    out = run_task(db, project.id, "draft_issue", {
        "project_name": project.name,
        "requirement": {"ref": r.display_id, "title": r.title, "description": r.description, "type": r.type,
                        "priority": r.priority, "acceptance_criteria": r.acceptance_criteria},
        "evidence": ev})
    body = out.body + f"\n\n---\nGenerated from approved requirement {r.display_id} (project '{project.name}').\n" \
        + marker(project.id, r.id)
    return {"requirement_id": str(r.id), "ref": r.display_id, "title": out.title, "body": body, "labels": out.labels}


def preview(db: Session, project: Project, ids: list[uuid.UUID], repo: str) -> list[dict]:
    reqs = _requirements(db, project.id, ids)
    mapped = {m.requirement_id: m for m in db.scalars(select(ExternalIssueMapping).where(
        ExternalIssueMapping.project_id == project.id, ExternalIssueMapping.repository == repo,
        ExternalIssueMapping.requirement_id.in_([r.id for r in reqs])))}
    out = []
    for r in reqs:
        d = draft(db, project, r)
        m = mapped.get(r.id)
        d["already_created"] = {"number": m.issue_number, "url": m.issue_url} if m else None
        out.append(d)
    return out


def configure(db: Session, project_id: uuid.UUID, tracker: IssueTracker, repo: str, user_id: uuid.UUID) -> IntegrationConnection:
    if not tracker.validate_repository(repo):
        raise BadRequest("Repository is invalid or not accessible with the configured credentials", "invalid_repository")
    conn = db.scalar(select(IntegrationConnection).where(IntegrationConnection.project_id == project_id,
                                                         IntegrationConnection.provider == "github"))
    if conn:
        conn.repository, conn.validated = repo, True
    else:
        conn = IntegrationConnection(project_id=project_id, provider="github", repository=repo, validated=True)
        db.add(conn)
    audit(db, "integration.configured", project_id, user_id, "integration", repo, provider=tracker.name)
    db.flush()
    return conn


def _record(db: Session, project_id: uuid.UUID, req_id: uuid.UUID, repo: str, issue: CreatedIssue) -> None:
    db.add(ExternalIssueMapping(project_id=project_id, requirement_id=req_id, provider="github", repository=repo,
                                issue_number=issue.number, issue_url=issue.url))
    try:
        db.flush()
    except IntegrityError:  # concurrent request mapped it first: unique constraints are the final guard
        db.rollback()


def create_issues(db: Session, project: Project, ids: list[uuid.UUID], repo: str, confirm: bool,
                  tracker: IssueTracker, user_id: uuid.UUID) -> dict:
    if confirm is not True:
        raise Conflict("Explicit confirmation is required before creating external issues", "confirmation_required")
    conn = db.scalar(select(IntegrationConnection).where(IntegrationConnection.project_id == project.id,
                                                         IntegrationConnection.provider == "github"))
    if not conn or conn.repository != repo or not conn.validated:
        raise BadRequest("Configure and validate this repository for the project first", "integration_not_configured")
    reqs = _requirements(db, project.id, ids)
    results: list[dict] = []
    stop = False
    for r in reqs:
        item = {"requirement_id": str(r.id), "ref": r.display_id}
        existing = db.scalar(select(ExternalIssueMapping).where(
            ExternalIssueMapping.project_id == project.id, ExternalIssueMapping.repository == repo,
            ExternalIssueMapping.requirement_id == r.id))
        if existing:
            results.append({**item, "status": "skipped_existing", "number": existing.issue_number, "url": existing.issue_url})
            continue
        if stop:
            results.append({**item, "status": "retry", "error": "Not attempted: rate limit reached earlier in this batch"})
            continue
        try:
            found = tracker.find_by_marker(repo, marker(project.id, r.id))  # reconcile before (re)creating
            if found:
                _record(db, project.id, r.id, repo, found)
                results.append({**item, "status": "reconciled", "number": found.number, "url": found.url})
                continue
            d = draft(db, project, r)
            issue = tracker.create_issue(repo, d["title"], d["body"], d["labels"])
            _record(db, project.id, r.id, repo, issue)
            results.append({**item, "status": "created", "number": issue.number, "url": issue.url})
        except TrackerRateLimited:
            stop = True
            results.append({**item, "status": "retry", "error": "GitHub rate limit reached; retry later"})
        except TrackerUncertain:
            try:  # outcome unknown: look for our marker before reporting
                found = tracker.find_by_marker(repo, marker(project.id, r.id))
            except TrackerError:
                found = None
            if found:
                _record(db, project.id, r.id, repo, found)
                results.append({**item, "status": "reconciled", "number": found.number, "url": found.url})
            else:
                results.append({**item, "status": "retry", "error": "Outcome uncertain; retrying will reconcile first"})
        except TrackerError as e:
            results.append({**item, "status": "failed", "error": str(e)})
    ok = sum(1 for x in results if x["status"] in ("created", "reconciled", "skipped_existing"))
    overall = "success" if ok == len(results) else ("failed" if ok == 0 else "partial")
    audit(db, "integration.issues_created", project.id, user_id, "integration", repo, overall=overall,
          created=[x["ref"] for x in results if x["status"] == "created"])
    return {"overall": overall, "results": results}
