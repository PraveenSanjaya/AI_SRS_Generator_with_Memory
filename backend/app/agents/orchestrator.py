"""Six specialized AI agents with explicit contracts and deterministic/LLM-backed execution."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import AgentMetadata, AgentResult
from app.ai.runner import run_task
from app.models import (
    ClarificationQuestion,
    Conflict,
    Decision,
    Project,
    Requirement,
    Source,
    SrsVersion,
)


class RequirementExtractionAgent:
    meta = AgentMetadata(
        name="RequirementExtractionAgent",
        role="Extracts functional, non-functional, interface, data, and constraint requirements with verbatim evidence.",
        responsibilities=("Identify requirements", "Extract actors", "Cite verbatim evidence"),
    )

    def run(self, db: Session, project_id: uuid.UUID, chunks: list[dict], existing_texts: list[str]) -> AgentResult:
        out = run_task(db, project_id, "extract_requirements", {
            "chunks": chunks,
            "project_requirement_text": existing_texts,
        }).model_dump()
        return AgentResult(agent=self.meta.name, status="ok", data=out)


class ProjectAnalysisAgent:
    meta = AgentMetadata(
        name="ProjectAnalysisAgent",
        role="Analyzes project objectives, scope boundaries, stakeholders, and workflows.",
        responsibilities=("Analyze objectives & scope", "Identify stakeholders", "Map coverage gaps"),
    )

    def run(self, db: Session, project_id: uuid.UUID) -> AgentResult:
        proj = db.get(Project, project_id)
        assert proj is not None
        reqs = db.scalars(select(Requirement).where(Requirement.project_id == project_id)).all()
        sources = db.scalars(select(Source).where(Source.project_id == project_id)).all()
        decs = db.scalars(select(Decision).where(
            Decision.project_id == project_id, Decision.status == "active", Decision.approval_state == "approved"
        )).all()
        actors = sorted({a for r in reqs for a in (r.actors or [])})
        by_type: dict[str, int] = {}
        for r in reqs:
            by_type[r.type] = by_type.get(r.type, 0) + 1
        workflows = [r.title for r in reqs if r.type == "functional"][:6]
        gaps: list[str] = []
        if not sources:
            gaps.append("No sources uploaded yet.")
        if by_type.get("non_functional", 0) == 0:
            gaps.append("No non-functional requirements (performance, security, availability) identified yet.")
        if not actors:
            gaps.append("No user roles or stakeholders extracted yet.")
        return AgentResult(
            agent=self.meta.name,
            status="ok",
            data={
                "project_name": proj.name,
                "objectives": proj.goals or proj.description or "Not specified",
                "stakeholders": actors,
                "requirement_breakdown": by_type,
                "key_workflows": workflows,
                "confirmed_decisions": len(decs),
                "source_count": len(sources),
                "coverage_gaps": gaps,
            },
        )


class RequirementValidationAgent:
    meta = AgentMetadata(
        name="RequirementValidationAgent",
        role="Detects duplicates, contradictions, missing acceptance criteria, and incomplete requirements.",
        responsibilities=("Detect conflicts & duplicates", "Check acceptance criteria", "Flag unapproved items"),
    )

    def run(self, db: Session, project_id: uuid.UUID) -> AgentResult:
        reqs = db.scalars(select(Requirement).where(Requirement.project_id == project_id)).all()
        open_conflicts = db.scalars(select(Conflict).where(
            Conflict.project_id == project_id, Conflict.status == "open"
        )).all()
        missing_ac = [r.display_id for r in reqs if r.status in ("draft", "approved") and not r.acceptance_criteria]
        ai_suggestions = [r.display_id for r in reqs if r.origin == "ai_suggestion" and r.status != "approved"]
        return AgentResult(
            agent=self.meta.name,
            status="ok",
            data={
                "total_requirements": len(reqs),
                "open_conflicts": len(open_conflicts),
                "missing_acceptance_criteria": missing_ac,
                "unreviewed_ai_suggestions": ai_suggestions,
            },
        )


class FollowUpQuestionAgent:
    meta = AgentMetadata(
        name="FollowUpQuestionAgent",
        role="Generates prioritized clarification questions for missing or ambiguous rules.",
        responsibilities=("Detect ambiguity", "Prioritize critical questions", "Avoid duplicate questions"),
    )

    def run(self, db: Session, project_id: uuid.UUID, req_payload: list[dict]) -> AgentResult:
        out = run_task(db, project_id, "generate_questions", {"requirements": req_payload}).model_dump()
        return AgentResult(agent=self.meta.name, status="ok", data=out)


class SrsGenerationAgent:
    meta = AgentMetadata(
        name="SrsGenerationAgent",
        role="Synthesizes validated project snapshots into structured IEEE-style SRS sections.",
        responsibilities=("Generate SRS narrative", "Preserve traceability", "Label unresolved items"),
    )

    def run(self, db: Session, project_id: uuid.UUID, payload: dict) -> AgentResult:
        out = run_task(db, project_id, "generate_srs_narrative", payload).model_dump()
        return AgentResult(agent=self.meta.name, status="ok", data=out)


class QualityAssuranceAgent:
    meta = AgentMetadata(
        name="QualityAssuranceAgent",
        role="Audits generated SRS versions for completeness, traceability, consistency, and readiness.",
        responsibilities=("Verify all 16 sections", "Check traceability", "Score readiness & suggest fixes"),
    )

    def run(self, db: Session, project_id: uuid.UUID, version: SrsVersion) -> AgentResult:
        sections = version.sections or []
        snap = version.snapshot or {}
        reqs = snap.get("requirements", [])
        open_qs = snap.get("open_questions", [])
        open_conflicts = snap.get("open_conflicts", [])

        incomplete_sections = [
            s["title"] for s in sections if len((s.get("content") or "").strip()) < 20
        ]
        missing_evidence = [r["ref"] for r in reqs if not r.get("evidence")]
        missing_ac = [r["ref"] for r in reqs if not r.get("acceptance_criteria")]
        has_nfr = any(r.get("type") == "non_functional" for r in reqs)

        suggestions: list[str] = []
        score = 100
        if len(sections) < 16:
            score -= 20
            suggestions.append(f"Expected 16 SRS sections; found {len(sections)}.")
        if not reqs:
            score -= 30
            suggestions.append("No approved requirements are included in this SRS version. Approve candidate requirements first.")
        if open_conflicts:
            score -= min(25, len(open_conflicts) * 10)
            suggestions.append(f"Resolve {len(open_conflicts)} open conflict(s) under Requirements before final approval.")
        if open_qs:
            score -= min(15, len(open_qs) * 5)
            suggestions.append(f"Answer {len(open_qs)} open clarification question(s) to eliminate ambiguities.")
        if not has_nfr:
            score -= 10
            suggestions.append("Add and approve at least one measurable non-functional requirement (performance, security, availability).")
        if missing_ac:
            score -= min(10, len(missing_ac) * 2)
            suggestions.append(f"Add testable acceptance criteria to: {', '.join(missing_ac[:5])}.")
        if missing_evidence:
            score -= min(10, len(missing_evidence) * 2)
            suggestions.append(f"Link source evidence to: {', '.join(missing_evidence[:5])}.")
        if incomplete_sections:
            score -= 5
            suggestions.append(f"Expand brief sections: {', '.join(incomplete_sections[:3])}.")

        score = max(0, score)
        verdict = "ready_for_approval" if score >= 85 and not open_conflicts else (
            "needs_review" if score >= 55 else "incomplete_draft"
        )
        return AgentResult(
            agent=self.meta.name,
            status="ok",
            data={
                "version": version.version,
                "score": score,
                "verdict": verdict,
                "section_count": len(sections),
                "approved_requirements_count": len(reqs),
                "traceable_requirements_count": len(reqs) - len(missing_evidence),
                "open_questions_count": len(open_qs),
                "open_conflicts_count": len(open_conflicts),
                "incomplete_sections": incomplete_sections,
                "suggestions": suggestions,
            },
        )


def list_agents() -> list[dict]:
    agents = [
        RequirementExtractionAgent.meta,
        ProjectAnalysisAgent.meta,
        RequirementValidationAgent.meta,
        FollowUpQuestionAgent.meta,
        SrsGenerationAgent.meta,
        QualityAssuranceAgent.meta,
    ]
    return [{"name": a.name, "role": a.role, "responsibilities": list(a.responsibilities)} for a in agents]


def run_project_diagnostics(db: Session, project_id: uuid.UUID) -> dict:
    analysis = ProjectAnalysisAgent().run(db, project_id)
    validation = RequirementValidationAgent().run(db, project_id)
    open_qs = db.scalars(select(ClarificationQuestion).where(
        ClarificationQuestion.project_id == project_id, ClarificationQuestion.status == "open"
    )).all()
    return {
        "agents": list_agents(),
        "analysis": analysis.data,
        "validation": validation.data,
        "open_questions_count": len(open_qs),
    }
