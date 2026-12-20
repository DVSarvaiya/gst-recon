import math
import re
from dataclasses import dataclass
from typing import Iterable, Optional

from app.ai.rag.ingest import ChunkPayload, deterministic_local_embedding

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


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def hybrid_search_chunks(
    query: str,
    chunks: Iterable[ChunkPayload],
    *,
    tenant_id: Optional[int] = None,
    top_k: int = 4,
    min_score: Optional[float] = None,
) -> list[RetrievedChunk]:
    """
    Hybrid keyword + vector retrieval filtered by tenant (null = shared public rules).
    Preserves exact section/number matches (e.g. 16(2)(aa), 36(4), SOP-1) via keyword boost.
    """
    if min_score is None:
        try:
            from app.core.config import get_settings

            threshold = get_settings().RAG_MIN_SIMILARITY
        except ImportError:
            threshold = 0.25
    else:
        threshold = min_score

    q_tokens = _tokenize(query)
    q_lower = query.lower()
    q_vec = deterministic_local_embedding(query)

    # Extract section/rule numbers like 16(2)(aa), 36(4), 183/15/2022, sop-1
    special_refs = re.findall(r"(?:section\s+\d+[a-z0-9()]*|rule\s+\d+[a-z0-9()]*|sop-\d+|\d+\(\d+\))", q_lower)

    scored: list[RetrievedChunk] = []
    for ch in chunks:
        if ch.tenant_id is not None and ch.tenant_id != tenant_id:
            continue

        c_tokens = _tokenize(ch.text + " " + ch.section)
        overlap = len(q_tokens & c_tokens)
        keyword_score = overlap / max(len(q_tokens), 1)

        # Exact section/reference boost
        ref_boost = 0.0
        haystack = (ch.section + " " + ch.text).lower()
        for ref in special_refs:
            if ref in haystack:
                ref_boost += 0.35

        vec_score = _cosine(q_vec, deterministic_local_embedding(ch.text))
        combined = min(1.0, 0.55 * keyword_score + 0.35 * vec_score + ref_boost)

        if combined >= threshold:
            scored.append(
                RetrievedChunk(
                    source=ch.source,
                    section=ch.section,
                    text=ch.text,
                    score=round(combined, 4),
                    url=ch.url,
                    tenant_id=ch.tenant_id,
                )
            )

    scored.sort(key=lambda r: r.score, reverse=True)
    return scored[:top_k]
