import re
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.ai.rag.ingest import embed_query
from app.db.models import KbChunk

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for",
    "from", "how", "if", "in", "is", "it", "of", "on", "or", "should", "that",
    "the", "their", "this", "to", "what", "when", "where", "which", "who", "why",
    "with", "we", "our", "you", "your",
}


@dataclass
class RetrievedChunk:
    source: str
    section: str
    text: str
    score: float
    url: Optional[str] = None
    tenant_id: Optional[int] = None


def _tokenize(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]+", text.lower())
        if len(t) > 1 and t not in STOPWORDS
    }


def vector_candidates(
    session: Session,
    tenant_id: Optional[int],
    query_vec: list[float],
    scope: str,
    limit: int = 20,
) -> Sequence[Any]:
    """Fetch top-N pgvector cosine-distance candidates scoped strictly to rules or one tenant."""
    stmt = select(
        KbChunk,
        KbChunk.embedding.cosine_distance(query_vec).label("dist"),
    ).where(KbChunk.embedding.is_not(None))
    if scope == "rules":
        stmt = stmt.where(KbChunk.tenant_id.is_(None))
    else:
        if tenant_id is None:
            return []
        stmt = stmt.where(KbChunk.tenant_id == tenant_id)
    return session.execute(stmt.order_by("dist").limit(limit)).all()


async def avector_candidates(
    session: AsyncSession,
    tenant_id: Optional[int],
    query_vec: list[float],
    scope: str,
    limit: int = 20,
) -> Sequence[Any]:
    """Async variant of vector_candidates for FastAPI endpoints."""
    stmt = select(
        KbChunk,
        KbChunk.embedding.cosine_distance(query_vec).label("dist"),
    ).where(KbChunk.embedding.is_not(None))
    if scope == "rules":
        stmt = stmt.where(KbChunk.tenant_id.is_(None))
    else:
        if tenant_id is None:
            return []
        stmt = stmt.where(KbChunk.tenant_id == tenant_id)
    res = await session.execute(stmt.order_by("dist").limit(limit))
    return res.all()


def _rerank_candidates(
    query: str,
    candidates: Sequence[Any],
    *,
    top_k: int = 4,
    min_score: Optional[float] = None,
) -> list[RetrievedChunk]:
    """Apply keyword overlap and exact GST section/rule boosts to pgvector candidates."""
    if min_score is None:
        from app.core.config import get_settings

        threshold = get_settings().RAG_MIN_SIMILARITY
    else:
        threshold = min_score

    q_tokens = _tokenize(query)
    q_lower = query.lower()
    special_refs = re.findall(
        r"(?:section\s+\d+[a-z0-9()]*|rule\s+\d+[a-z0-9()]*|sop-\d+|\d+\(\d+\))",
        q_lower,
    )

    scored: list[RetrievedChunk] = []
    for chunk, dist in candidates:
        vec_sim = max(0.0, min(1.0, 1.0 - float(dist)))
        c_tokens = _tokenize(chunk.text + " " + chunk.section)
        overlap = len(q_tokens & c_tokens)
        keyword_score = overlap / max(len(q_tokens), 1)

        ref_boost = 0.0
        haystack = (chunk.section + " " + chunk.text).lower()
        for ref in special_refs:
            if ref in haystack:
                ref_boost += 0.25
        ref_boost = min(0.35, ref_boost)

        combined = min(1.0, 0.75 * vec_sim + 0.15 * keyword_score + ref_boost)
        if combined >= threshold:
            scored.append(
                RetrievedChunk(
                    source=chunk.source,
                    section=chunk.section,
                    text=chunk.text,
                    score=round(combined, 4),
                    url=chunk.url,
                    tenant_id=chunk.tenant_id,
                )
            )

    scored.sort(key=lambda r: r.score, reverse=True)
    return scored[:top_k]


def hybrid_search_db(
    session: Session,
    query: str,
    *,
    tenant_id: Optional[int] = None,
    scope: str = "rules",
    top_k: int = 4,
    min_score: Optional[float] = None,
    limit: int = 20,
) -> list[RetrievedChunk]:
    """Query pgvector for top-20 candidates, rerank with lexical + section boost, return top-4."""
    query_vec = embed_query(query)
    candidates = vector_candidates(session, tenant_id, query_vec, scope, limit=limit)
    return _rerank_candidates(query, candidates, top_k=top_k, min_score=min_score)


async def ahybrid_search_db(
    session: AsyncSession,
    query: str,
    *,
    tenant_id: Optional[int] = None,
    scope: str = "rules",
    top_k: int = 4,
    min_score: Optional[float] = None,
    limit: int = 20,
) -> list[RetrievedChunk]:
    """Async pgvector + hybrid reranking search."""
    query_vec = embed_query(query)
    candidates = await avector_candidates(session, tenant_id, query_vec, scope, limit=limit)
    return _rerank_candidates(query, candidates, top_k=top_k, min_score=min_score)
