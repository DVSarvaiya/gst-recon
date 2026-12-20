from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.orm import Session


@dataclass
class ChunkPayload:
    source: str
    section: str
    text: str
    url: Optional[str] = None
    tenant_id: Optional[int] = None


def chunk_markdown_by_heading(
    content: str,
    source: str,
    url: Optional[str] = None,
    tenant_id: Optional[int] = None,
    max_words: int = 450,
    overlap_words: int = 40,
) -> list[ChunkPayload]:
    """Split markdown/SOP text by ## heading (target ~500-800 tokens with small overlap)."""
    lines = content.splitlines()
    sections: list[tuple[str, list[str]]] = []
    current_section = "Overview"
    buffer: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            if buffer:
                sections.append((current_section, buffer))
                buffer = []
            current_section = stripped.lstrip("#").strip()
        elif stripped.startswith("# ") and not buffer:
            current_section = stripped.lstrip("#").strip()
        else:
            buffer.append(line)

    if buffer:
        sections.append((current_section, buffer))

    chunks: list[ChunkPayload] = []
    for section_title, sec_lines in sections:
        body = "\n".join(sec_lines).strip()
        if not body:
            continue
        words = body.split()
        if len(words) <= max_words:
            chunks.append(
                ChunkPayload(
                    source=source,
                    section=section_title,
                    text=f"{section_title}\n{body}",
                    url=url,
                    tenant_id=tenant_id,
                )
            )
        else:
            start = 0
            while start < len(words):
                end = min(len(words), start + max_words)
                chunk_text = " ".join(words[start:end])
                chunks.append(
                    ChunkPayload(
                        source=source,
                        section=section_title,
                        text=f"{section_title}\n{chunk_text}",
                        url=url,
                        tenant_id=tenant_id,
                    )
                )
                if end == len(words):
                    break
                start = max(0, end - overlap_words)

    return chunks


def _resolve_fastembed_model() -> str:
    from app.core.config import get_settings

    settings = get_settings()
    model = (settings.EMBEDDING_MODEL or "").strip()
    if not model or model == "text-embedding-3-small":
        return "BAAI/bge-small-en-v1.5"
    return model


@lru_cache(maxsize=1)
def get_embedding_model(model_name: Optional[str] = None):
    """Load the fastembed ONNX embedding model once per process."""
    from fastembed import TextEmbedding

    resolved = model_name or _resolve_fastembed_model()
    return TextEmbedding(model_name=resolved)


def embed_texts(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    """
    Embed texts in batches using fastembed (BAAI/bge-small-en-v1.5, 384-dim) by default,
    or OpenAI embeddings when EMBEDDING_PROVIDER='openai' and an API key is configured.
    """
    if not texts:
        return []

    from app.core.config import get_settings

    settings = get_settings()
    provider = settings.EMBEDDING_PROVIDER.lower().strip()
    emb_key = settings.EMBEDDING_API_KEY or (
        settings.OPENAI_API_KEY if provider == "openai" else ""
    )
    if provider == "openai" and emb_key:
        from langchain_openai import OpenAIEmbeddings

        client = OpenAIEmbeddings(
            model=settings.EMBEDDING_MODEL,
            api_key=emb_key,
            base_url=settings.EMBEDDING_BASE_URL or None,
            dimensions=settings.EMBEDDING_DIM,
        )
        return client.embed_documents(texts)

    model = get_embedding_model(_resolve_fastembed_model())
    return [[float(x) for x in vec] for vec in model.embed(texts, batch_size=batch_size)]


def embed_query(query: str) -> list[float]:
    """Compute a single query vector at search time."""
    return embed_texts([query], batch_size=1)[0]


def reingest_all_kb_documents(session: Session) -> int:
    """Re-chunk and batch-embed all shared GST rules and per-tenant SOP documents."""
    from app.db.models import KbChunk, KbDocument

    docs = session.execute(select(KbDocument).order_by(KbDocument.id.asc())).scalars().all()
    if not docs:
        return 0

    session.execute(delete(KbChunk))
    session.flush()

    total_chunks = 0
    for doc in docs:
        chunks = chunk_markdown_by_heading(
            doc.content,
            source=doc.source,
            url=doc.url,
            tenant_id=doc.tenant_id,
        )
        if not chunks:
            continue
        embeddings = embed_texts([c.text for c in chunks], batch_size=32)
        for c, emb in zip(chunks, embeddings):
            session.add(
                KbChunk(
                    document_id=doc.id,
                    tenant_id=doc.tenant_id,
                    source=c.source,
                    section=c.section,
                    url=c.url,
                    text=c.text,
                    embedding=emb,
                )
            )
            total_chunks += 1

    session.commit()
    return total_chunks


def ensure_kb_chunks_embedded(session: Session) -> int:
    """Backfill embeddings if any kb_chunks row has NULL embedding (e.g. post-migration)."""
    from app.db.models import KbChunk

    missing = session.execute(
        select(KbChunk.id).where(KbChunk.embedding.is_(None)).limit(1)
    ).scalar_one_or_none()
    if missing is None:
        return 0
    return reingest_all_kb_documents(session)


if __name__ == "__main__":
    from app.db.session import SyncSessionLocal

    with SyncSessionLocal() as db:
        count = reingest_all_kb_documents(db)
        print(f"Re-indexed {count} KB chunks into pgvector.")
