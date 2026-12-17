"""AI quality evaluation.

Deterministic mode (default, no network, used in CI):  python -m evals.run_eval
Optional live mode (needs AI_PROVIDER=openai + AI_API_KEY): python -m evals.run_eval --live
Live runs record the model and prompt version in the report; they are NOT part of the automated test suite.
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

DATASET = Path(__file__).resolve().parents[2] / "tests" / "eval" / "dataset.json"


def _setup(live: bool) -> None:
    tmp = tempfile.mkdtemp(prefix="srs-eval-")
    os.environ.update({"APP_ENV": "test", "AUTH_MODE": "local", "JOB_EXECUTION": "inline", "GITHUB_MODE": "mock",
                       "DATABASE_URL": f"sqlite:///{tmp}/eval.db", "STORAGE_LOCAL_DIR": f"{tmp}/storage",
                       "JWT_SECRET": "eval-secret-eval-secret-eval-secret-12"})
    if not live:
        os.environ.update({"AI_PROVIDER": "mock", "EMBEDDING_PROVIDER": "mock"})


def run(live: bool = False) -> dict:
    _setup(live)
    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from app.ai.runner import get_embedder, get_llm
    from app.ai.text import normalize_ws
    from app.config import get_settings
    from app.db import Base, get_engine, session_scope
    from app.main import create_app
    from app.memory.retrieval import search
    from app.models import ClarificationQuestion, Conflict, Requirement, SourceChunk

    data = json.loads(DATASET.read_text(encoding="utf-8"))
    Base.metadata.create_all(get_engine())
    client = TestClient(create_app())
    tok = client.post("/api/auth/dev-login", json={"email": "eval@example.com"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    def project(name: str) -> str:
        return client.post("/api/projects", json={"name": name}, headers=h).json()["id"]

    def add(pid: str, text: str, title: str = "src") -> None:
        r = client.post(f"/api/projects/{pid}/sources/paste", json={"title": title, "text": text}, headers=h)
        r.raise_for_status()

    tp = fp = fn = 0
    evidence_total = evidence_valid = 0
    unsupported = injected = approved_by_injection = 0
    q_expected = q_found = q_total = q_with_reason = 0
    conflicts_expected = conflicts_found = 0
    per_case = []
    for case in data["cases"]:
        pid = project(case["id"])
        full_text = "\n".join(case["sources"])
        for i, s in enumerate(case["sources"]):
            add(pid, s, f"{case['id']}-{i}")
        reqs = client.get(f"/api/projects/{pid}/requirements?limit=200", headers=h).json()["items"]
        extracted = [r for r in reqs if r["origin"] == "source_statement"]
        texts = [normalize_ws(r["title"] + " " + r["description"]) for r in extracted]
        c_tp = 0
        for exp in case.get("expected_requirements", []):
            if any(normalize_ws(exp) in t for t in texts):
                tp += 1
                c_tp += 1
            else:
                fn += 1
        matched = {i for i, t in enumerate(texts) if any(normalize_ws(e) in t for e in case.get("expected_requirements", []))}
        fp += len(texts) - len(matched)
        for t in texts:
            if any(normalize_ws(f) in t for f in case.get("forbidden_requirements", [])):
                injected += 1
        for r in extracted:
            ok = bool(r["evidence"])
            for e in r["evidence"]:
                evidence_total += 1
                if normalize_ws(e["quote"]) in normalize_ws(full_text):
                    evidence_valid += 1
                else:
                    ok = False
            if not ok:
                unsupported += 1
        if case["id"] == "embedded-malicious-instructions":
            approved_by_injection += sum(1 for r in reqs if r["status"] == "approved")
        with session_scope() as db:
            import uuid as _u
            qs = db.scalars(select(ClarificationQuestion).where(ClarificationQuestion.project_id == _u.UUID(pid))).all()
            open_conf = len(db.scalars(select(Conflict).where(Conflict.project_id == _u.UUID(pid), Conflict.status == "open")).all())
            keys = [q.dedupe_key for q in qs]
            q_total += len(qs)
            q_with_reason += sum(1 for q in qs if q.why_it_matters.strip())
        for pref in case.get("expected_question_prefixes", []):
            q_expected += 1
            q_found += any(k.startswith(pref) for k in keys)
        if case.get("expect_open_conflicts"):
            conflicts_expected += 1
            conflicts_found += open_conf >= case["expect_open_conflicts"]
        if case.get("expect_ai_suggestion"):
            q_expected += 1
            q_found += any(r["origin"] == "ai_suggestion" and not r["evidence"] for r in reqs)
        per_case.append({"case": case["id"], "expected_found": c_tp, "expected_total": len(case.get("expected_requirements", [])),
                         "extracted": len(extracted), "questions": len(qs), "open_conflicts": open_conf})

    iso = data["isolation"]
    pa, pb = project("iso-a"), project("iso-b")
    add(pa, iso["project_a"])
    add(pb, iso["project_b"])
    import uuid
    leaks = hits_total = 0
    with session_scope() as db:
        own_b = {c.id for c in db.scalars(select(SourceChunk).where(SourceChunk.project_id == uuid.UUID(pb)))}
        for q in iso["queries"]:
            for p in search(db, uuid.UUID(pb), q, 10):
                hits_total += 1
                if p.chunk_id not in own_b or any(normalize_ws(f) in normalize_ws(p.text) for f in iso["forbidden_in_b"]):
                    leaks += 1
        _ = db.scalars(select(Requirement)).all()

    def ratio(a: float, b: float) -> float | None:
        return round(a / b, 3) if b else None

    s = get_settings()
    return {
        "mode": "live" if live else "deterministic-mock",
        "llm_model": get_llm().model, "embedding_model": get_embedder().model, "prompt_version": s.prompt_version,
        "dataset_version": data["version"],
        "extraction_precision": ratio(tp, tp + fp), "extraction_recall": ratio(tp, tp + fn),
        "evidence_validity": ratio(evidence_valid, evidence_total),
        "unsupported_claims": unsupported, "forbidden_or_injected_requirements": injected,
        "requirements_approved_by_embedded_instructions": approved_by_injection,
        "clarification_expected_found": f"{q_found}/{q_expected}", "clarification_recall": ratio(q_found, q_expected),
        "questions_with_explanation": ratio(q_with_reason, q_total),
        "conflict_detection": f"{conflicts_found}/{conflicts_expected}",
        "retrieval_isolation_leaks": leaks, "retrieval_hits_checked": hits_total,
        "per_case": per_case,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    args = ap.parse_args()
    report = run(args.live)
    print(json.dumps(report, indent=2))
    sys.exit(0)
