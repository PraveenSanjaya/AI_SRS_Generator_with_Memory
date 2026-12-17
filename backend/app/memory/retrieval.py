"""Hybrid retrieval over project source chunks.

Authorization/filtering (project_id + current embedding model) is applied in SQL *before*
any candidate is scored, so other projects' data can never enter the result set.
"""
import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.ai.embeddings import cosine
from app.ai.runner import get_embedder
from app.ai.text import stems
from app.models import Requirement, RequirementEvidence, Source, SourceChunk

ID_RX = re.compile(r"\b(?:FR|NFR|IR|DR|CON|DEC)-\d{3}\b", re.I)


@dataclass
class Passage:
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    source_title: str
    location: str
    text: str
    score: float
    matched_by: list[str] = field(default_factory=list)


def search(db: Session, project_id: uuid.UUID, query: str, k: int = 5) -> list[Passage]:
    emb = get_embedder()
    qvec = emb.embed([query])[0]
    qstems = stems(query)

    base = select(SourceChunk, Source.title).join(Source, Source.id == SourceChunk.source_id).where(
        SourceChunk.project_id == project_id,
        Source.project_id == project_id,
        SourceChunk.embedding_model == emb.model,
        SourceChunk.embedding_dim == emb.dim,
    )
    rows: list[tuple[SourceChunk, str]]
    if db.get_bind().dialect.name == "postgresql":
        vec_lit = "[" + ",".join(f"{x:.6f}" for x in qvec) + "]"
        rows = list(db.execute(base.order_by(
            text("source_chunks.embedding <=> CAST(:qv AS vector)").bindparams(qv=vec_lit)).limit(max(k * 8, 40))).all())
    else:
        rows = list(db.execute(base.limit(5000)).all())

    scored: dict[uuid.UUID, Passage] = {}
    for chunk, title in rows:
        sem = max(cosine(qvec, chunk.embedding or []), 0.0)
        cs = stems(chunk.text)
        kw = len(qstems & cs) / len(qstems) if qstems else 0.0
        matched = (["semantic"] if sem > 0.2 else []) + (["keyword"] if kw > 0 else [])
        scored[chunk.id] = Passage(chunk.id, chunk.source_id, title, chunk.location, chunk.text,
                                   0.55 * sem + 0.45 * kw, matched)

    # exact requirement-ID lookup: boost chunks that are evidence for the referenced requirement
    ids = {m.upper() for m in ID_RX.findall(query)}
    if ids:
        ev = db.execute(select(RequirementEvidence.chunk_id).join(
            Requirement, Requirement.id == RequirementEvidence.requirement_id).where(
            Requirement.project_id == project_id, Requirement.display_id.in_(ids))).scalars().all()
        for cid in ev:
            if cid in scored:
                scored[cid].score += 1.0
                scored[cid].matched_by.append("exact_id")
    out = sorted((p for p in scored.values() if p.score > 0.05), key=lambda p: -p.score)
    return out[:k]
