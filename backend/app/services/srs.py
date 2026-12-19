"""SRS generation from a persisted snapshot, immutable versions, comparison and approval gating."""
import difflib
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.runner import get_embedder, get_llm, is_mock_mode, run_task
from app.config import get_settings
from app.errors import BadRequest, Conflict
from app.models import (
    ClarificationQuestion,
    Decision,
    Project,
    Requirement,
    Source,
    SourceChunk,
    SrsDocument,
    SrsVersion,
)
from app.models import Conflict as ConflictRow
from app.services import memory as memsvc
from app.services.audit import audit

SECTION_TITLES = [
    ("metadata", "1. Document Metadata and Revision History"),
    ("introduction", "2. Introduction and Purpose"),
    ("scope", "3. Product Scope"),
    ("definitions", "4. Definitions and Abbreviations"),
    ("stakeholders", "5. Stakeholders and User Classes"),
    ("perspective", "6. Product Perspective and Operating Environment"),
    ("functional", "7. Functional Requirements"),
    ("nonfunctional", "8. Non-Functional Requirements"),
    ("interfaces", "9. External Interface Requirements"),
    ("data", "10. Data Requirements"),
    ("constraints", "11. Constraints and Dependencies"),
    ("assumptions", "12. Assumptions"),
    ("acceptance", "13. Acceptance Criteria"),
    ("traceability", "14. Requirement Traceability Matrix"),
    ("open_items", "15. Open Questions and Unresolved Conflicts"),
    ("appendices", "16. Appendices and References"),
]


def build_snapshot(db: Session, project_id: uuid.UUID) -> dict:
    project = db.get(Project, project_id)
    assert project
    reqs = db.scalars(select(Requirement).where(Requirement.project_id == project_id)
                      .order_by(Requirement.display_id)).all()
    chunk_info = {c.id: c for c in db.scalars(select(SourceChunk).where(SourceChunk.project_id == project_id))}
    titles = {s.id: s.title for s in db.scalars(select(Source).where(Source.project_id == project_id))}

    def pack(r: Requirement) -> dict:
        return {"ref": r.display_id, "title": r.title, "description": r.description, "type": r.type,
                "priority": r.priority, "status": r.status, "origin": r.origin, "actors": r.actors,
                "acceptance_criteria": r.acceptance_criteria, "assumptions": r.assumptions, "revision": r.revision,
                "evidence": [{"source": titles.get(chunk_info[e.chunk_id].source_id, "?"),
                              "location": chunk_info[e.chunk_id].location, "quote": e.quote}
                             for e in r.evidence if e.chunk_id in chunk_info]}

    approved = [pack(r) for r in reqs if r.status == "approved"]
    candidates = [pack(r) for r in reqs if r.status in ("draft", "needs_clarification")]
    decisions = db.scalars(select(Decision).where(Decision.project_id == project_id, Decision.status == "active",
                                                  Decision.approval_state == "approved").order_by(Decision.display_id)).all()
    questions = db.scalars(select(ClarificationQuestion).where(
        ClarificationQuestion.project_id == project_id, ClarificationQuestion.status.in_(("open", "deferred")))).all()
    conflicts = db.scalars(select(ConflictRow).where(ConflictRow.project_id == project_id, ConflictRow.status == "open")).all()
    summary = memsvc.refresh_summary(db, project_id)
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "project": {"id": str(project.id), "name": project.name, "description": project.description, "goals": project.goals,
                    "is_demo": project.is_demo},
        "requirements": approved, "candidates": candidates,
        "decisions": [{"ref": d.display_id, "category": d.category, "topic": d.topic, "statement": d.statement} for d in decisions],
        "open_questions": [{"question": q.question, "why": q.why_it_matters, "critical": q.critical, "status": q.status} for q in questions],
        "open_conflicts": [{"kind": c.kind, "summary": c.summary} for c in conflicts],
        "actors": sorted({a for r in approved for a in r["actors"]}),
        "memory_summary": summary.content,
        "generation": {"llm": get_llm().model, "embedding": get_embedder().model, "prompt_version": get_settings().prompt_version,
                       "mock_ai": is_mock_mode()},
    }


def _table(header: list[str], rows: list[list[str]]) -> str:
    esc = lambda x: str(x).replace("|", "/").replace("\n", " ")  # noqa: E731
    return "\n".join(["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
                     + ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows])


def _req_block(reqs: list[dict]) -> str:
    if not reqs:
        return "_No approved requirements of this type yet._"
    parts = []
    for r in reqs:
        parts.append(f"### {r['ref']} {r['title']}\n{r['description']}\n- Priority: {r['priority']}\n"
                     f"- Actors: {', '.join(r['actors']) or 'not specified'}")
    return "\n\n".join(parts)


def render_metadata(project_name: str, version: int, status: str, generated_at: str, history: list[dict], mock_ai: bool) -> str:
    rows = [[str(h["version"]), h["date"], h["status"], h["note"]] for h in history]
    rows.append([str(version), generated_at[:10], status, "This version"])
    lines = [f"- Project: {project_name}", f"- Document: Software Requirements Specification, version {version}",
             f"- Status: {status}", f"- Generated: {generated_at}",
             "- Structure follows a conventional SRS outline. It is not certified against, or claimed to comply with, any standard."]
    if mock_ai:
        lines.append("- AI mode: MOCK provider (deterministic rules, not a language model).")
    return "\n".join(lines) + "\n\n### Revision history\n" + _table(["Version", "Date", "Status", "Note"], rows)


def render_sections(snap: dict, narrative: dict, version: int, status: str, history: list[dict]) -> dict[str, str]:
    reqs = snap["requirements"]
    by = lambda t: [r for r in reqs if r["type"] == t]  # noqa: E731
    unresolved_note = ""
    if snap["open_questions"] or snap["open_conflicts"]:
        unresolved_note = (f"\n\n> **DRAFT NOTICE:** {len(snap['open_questions'])} open question(s) and "
                           f"{len(snap['open_conflicts'])} unresolved conflict(s) remain; see section 15.")
    assumptions = [(r["ref"], a) for r in reqs + snap["candidates"] for a in r["assumptions"]]
    ac_rows = [[r["ref"], c] for r in reqs for c in r["acceptance_criteria"]]
    trace = [[r["ref"], r["type"].replace("_", " "), r["status"],
              "; ".join(f"{e['source']} ({e['location']})" for e in r["evidence"]) or "None (no source evidence)"]
             for r in reqs]
    sections = {
        "metadata": render_metadata(snap["project"]["name"], version, status, snap["generated_at"],
                                    history, snap["generation"]["mock_ai"]),
        "introduction": narrative["purpose"] + unresolved_note,
        "scope": narrative["scope"],
        "definitions": _table(["Term", "Definition"], [[d["term"], d["definition"]] for d in narrative["definitions"]]),
        "stakeholders": ("\n".join(f"- {a}" for a in snap["actors"]) or "_No actors confirmed yet._"),
        "perspective": narrative["perspective"],
        "functional": _req_block(by("functional")),
        "nonfunctional": _req_block(by("non_functional")),
        "interfaces": _req_block(by("interface")),
        "data": _req_block(by("data")),
        "constraints": _req_block(by("constraint")) + ("\n\n### Confirmed decisions\n" + "\n".join(
            f"- {d['ref']} ({d['category']}): {d['statement']}" for d in snap["decisions"]) if snap["decisions"] else ""),
        "assumptions": ("\n".join(f"- {ref}: {a}" for ref, a in assumptions) or "_No assumptions recorded._"),
        "acceptance": (_table(["Requirement", "Acceptance criterion"], ac_rows) if ac_rows
                       else "_No acceptance criteria recorded yet._"),
        "traceability": (_table(["Requirement", "Type", "Status", "Source evidence"], trace) if trace
                         else "_No approved requirements to trace._"),
        "open_items": "### Open questions\n" + ("\n".join(
            f"- {'**[CRITICAL]** ' if q['critical'] else ''}{q['question']} ({q['status']}) - {q['why']}"
            for q in snap["open_questions"]) or "_None._")
        + "\n\n### Unresolved conflicts\n" + ("\n".join(f"- {c['summary']}" for c in snap["open_conflicts"]) or "_None._")
        + "\n\n### Candidate requirements awaiting approval\n" + (
            "\n".join(f"- {c['ref']} {c['title']} ({c['status'].replace('_', ' ')}, origin: {c['origin'].replace('_', ' ')})"
                      for c in snap["candidates"]) or "_None._"),
        "appendices": "- Source documents are referenced by title and location in the traceability matrix.\n"
                      f"- Generation: model `{snap['generation']['llm']}`, embeddings `{snap['generation']['embedding']}`, "
                      f"prompt version `{snap['generation']['prompt_version']}`.",
    }
    return sections


def _history(db: Session, doc_id: uuid.UUID) -> list[dict]:
    return [{"version": v.version, "date": v.created_at.date().isoformat(), "status": v.status, "note": v.change_note or "-"}
            for v in db.scalars(select(SrsVersion).where(SrsVersion.srs_document_id == doc_id).order_by(SrsVersion.version))]


def latest(db: Session, doc_id: uuid.UUID) -> SrsVersion | None:
    return db.scalar(select(SrsVersion).where(SrsVersion.srs_document_id == doc_id).order_by(SrsVersion.version.desc()).limit(1))


def generate(db: Session, project_id: uuid.UUID, user_id: uuid.UUID | None, doc_id: uuid.UUID | None = None,
             title: str | None = None) -> SrsVersion:
    project = db.get(Project, project_id)
    assert project
    if doc_id:
        doc = db.get(SrsDocument, doc_id)
        if not doc or doc.project_id != project_id:
            raise BadRequest("SRS document not found")
    else:
        doc = SrsDocument(project_id=project_id, title=title or f"SRS - {project.name}")
        db.add(doc)
        db.flush()
    snap = build_snapshot(db, project_id)
    narrative = run_task(db, project_id, "generate_srs_narrative", {
        "project": snap["project"], "actors": snap["actors"],
        "requirement_counts": {t: sum(1 for r in snap["requirements"] if r["type"] == t) for t in
                               ("functional", "non_functional", "interface", "data", "constraint")},
        "decisions": snap["decisions"]}).model_dump()
    prev = latest(db, doc.id)
    version_no = (prev.version if prev else 0) + 1
    new = render_sections(snap, narrative, version_no, "draft", _history(db, doc.id))
    prev_by_key = {s["key"]: s for s in prev.sections} if prev else {}
    sections = []
    for key, title_ in SECTION_TITLES:
        old = prev_by_key.get(key)
        if old and old.get("manual") and old["content"] != new[key]:
            # never silently replace manual edits: keep them, offer the regenerated text alongside
            sections.append({"key": key, "title": title_, "content": old["content"], "manual": True,
                             "regenerated": new[key]})
        else:
            sections.append({"key": key, "title": title_, "content": new[key], "manual": False})
    v = SrsVersion(project_id=project_id, srs_document_id=doc.id, version=version_no, status="draft", sections=sections,
                   snapshot=snap, change_note="Regenerated from project data" if prev else "Initial draft", created_by=user_id)
    db.add(v)
    audit(db, "srs.generated", project_id, user_id, "srs_version", v.id, version=version_no)
    db.flush()
    return v


def save_edit(db: Session, doc: SrsDocument, base_version: int, edits: dict[str, str], note: str,
              user_id: uuid.UUID) -> SrsVersion:
    prev = latest(db, doc.id)
    assert prev
    if prev.version != base_version:
        raise Conflict(f"Version {prev.version} exists; reload before saving (you edited version {base_version})", "stale_version")
    keys = {s["key"] for s in prev.sections}
    unknown = set(edits) - keys
    if unknown:
        raise BadRequest(f"Unknown section(s): {', '.join(sorted(unknown))}")
    sections = []
    for s in prev.sections:
        s = dict(s)
        if s["key"] in edits and edits[s["key"]] != s["content"]:
            s["content"], s["manual"] = edits[s["key"]], True
            s.pop("regenerated", None)
        sections.append(s)
    if sections == prev.sections:
        raise BadRequest("No changes to save", "no_changes")
    v = SrsVersion(project_id=doc.project_id, srs_document_id=doc.id, version=prev.version + 1, status="draft",
                   sections=sections, snapshot=prev.snapshot, change_note=note or "Manual edit", created_by=user_id)
    db.add(v)
    audit(db, "srs.edited", doc.project_id, user_id, "srs_version", v.id, version=v.version)
    db.flush()
    return v


def compare(a: SrsVersion, b: SrsVersion) -> list[dict]:
    am, bm = {s["key"]: s for s in a.sections}, {s["key"]: s for s in b.sections}
    out = []
    for key, title in SECTION_TITLES:
        x, y = am.get(key), bm.get(key)
        if x and not y:
            state = "removed"
        elif y and not x:
            state = "added"
        elif x and y and x["content"] == y["content"]:
            state = "same"
        else:
            state = "changed"
        diff = "\n".join(difflib.unified_diff((x or {}).get("content", "").splitlines(), (y or {}).get("content", "").splitlines(),
                                              f"v{a.version}", f"v{b.version}", lineterm="", n=1)) if state != "same" else ""
        out.append({"key": key, "title": title, "state": state, "diff": diff})
    return out


def blockers(db: Session, project_id: uuid.UUID) -> list[str]:
    out = []
    n = db.scalar(select(func.count()).select_from(ConflictRow).where(ConflictRow.project_id == project_id, ConflictRow.status == "open"))
    if n:
        out.append(f"{n} unresolved conflict(s)")
    n = db.scalar(select(func.count()).select_from(ClarificationQuestion).where(
        ClarificationQuestion.project_id == project_id, ClarificationQuestion.critical.is_(True),
        ClarificationQuestion.status.in_(("open", "deferred"))))
    if n:
        out.append(f"{n} critical clarification question(s) unanswered")
    n = db.scalar(select(func.count()).select_from(Requirement).where(
        Requirement.project_id == project_id, Requirement.status == "approved", Requirement.type == "functional"))
    if not n:
        out.append("no approved functional requirements")
    return out


def approve(db: Session, v: SrsVersion, user_id: uuid.UUID, override_reason: str = "") -> SrsVersion:
    if v.status == "approved":
        raise Conflict("Version is already approved", "invalid_state")
    found = blockers(db, v.project_id)
    if found and not override_reason.strip():
        raise Conflict("Approval blocked: " + "; ".join(found), "approval_blocked")
    v.status, v.approved_by = "approved", user_id
    v.override_reason = override_reason.strip() if found else ""
    audit(db, "srs.approved", v.project_id, user_id, "srs_version", v.id, version=v.version,
          override_reason=v.override_reason, blockers=found)
    db.flush()
    return v


def regenerate_section(db: Session, base: SrsVersion, section_key: str, user_id: uuid.UUID) -> SrsVersion:
    valid_keys = {k for k, _ in SECTION_TITLES}
    if section_key not in valid_keys:
        raise BadRequest(f"Unknown section key: {section_key}")
    doc = db.get(SrsDocument, base.srs_document_id)
    assert doc is not None
    prev = latest(db, doc.id)
    assert prev is not None
    snap = build_snapshot(db, base.project_id)
    narrative = run_task(db, base.project_id, "generate_srs_narrative", {
        "project": snap["project"], "actors": snap["actors"],
        "requirement_counts": {t: sum(1 for r in snap["requirements"] if r["type"] == t) for t in
                               ("functional", "non_functional", "interface", "data", "constraint")},
        "decisions": snap["decisions"]}).model_dump()
    version_no = prev.version + 1
    fresh = render_sections(snap, narrative, version_no, "draft", _history(db, doc.id))
    sections = []
    for s in prev.sections:
        item = dict(s)
        if item["key"] == section_key:
            item["content"] = fresh[section_key]
            item["manual"] = False
            item.pop("regenerated", None)
        sections.append(item)
    v = SrsVersion(
        project_id=base.project_id,
        srs_document_id=doc.id,
        version=version_no,
        status="draft",
        sections=sections,
        snapshot=snap,
        change_note=f"Regenerated section: {section_key}",
        created_by=user_id,
    )
    db.add(v)
    audit(db, "srs.section_regenerated", base.project_id, user_id, "srs_version", v.id,
          section=section_key, version=version_no)
    db.flush()
    return v
