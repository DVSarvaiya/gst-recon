"""Switch kb_chunks.embedding to Vector(384) and add HNSW cosine index.

Revision ID: 0003_pgvector_384_hnsw
Revises: 0002_chat_history
Create Date: 2026-12-20
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0003_pgvector_384_hnsw"
down_revision: Union[str, None] = "0002_chat_history"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_kb_chunks_embedding_hnsw")
    op.drop_column("kb_chunks", "embedding")
    op.add_column("kb_chunks", sa.Column("embedding", Vector(384), nullable=True))
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_kb_chunks_embedding_hnsw "
        "ON kb_chunks USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_kb_chunks_embedding_hnsw")
    op.drop_column("kb_chunks", "embedding")
    op.add_column("kb_chunks", sa.Column("embedding", Vector(1536), nullable=True))
