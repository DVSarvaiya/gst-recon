from dataclasses import dataclass
import hashlib
import math
import re
from typing import Optional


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


def deterministic_local_embedding(text: str, dim: int = 1536) -> list[float]:
    """Deterministic lightweight bag-of-trigrams embedding for offline/test environments."""
    vec = [0.0] * dim
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    for tok in tokens:
        h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Use configured external embedding provider when EMBEDDING_PROVIDER != 'local'
    and an embedding API key is present; otherwise deterministic local embeddings
    (zero cost, works out-of-the-box with Groq or offline).
    """
    from app.core.config import get_settings

    settings = get_settings()
    emb_key = settings.EMBEDDING_API_KEY or (
        settings.OPENAI_API_KEY if settings.EMBEDDING_PROVIDER.lower() == "openai" else ""
    )
    if settings.EMBEDDING_PROVIDER.lower() != "local" and emb_key:
        try:
            from langchain_openai import OpenAIEmbeddings

            client = OpenAIEmbeddings(
                model=settings.EMBEDDING_MODEL,
                api_key=emb_key,
                base_url=settings.EMBEDDING_BASE_URL or None,
            )
            return client.embed_documents(texts)
        except Exception:
            pass
    return [deterministic_local_embedding(t, dim=settings.EMBEDDING_DIM) for t in texts]
