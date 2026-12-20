"""Add agent_runs.used_fallback, template_id links, carry-forward FK, and ims_action.

Revision ID: 0004_agent_transparency_carry_forward_ims
Revises: 0003_pgvector_384_hnsw
Create Date: 2026-12-20
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_transparency_and_ims"
down_revision: Union[str, None] = "0003_pgvector_384_hnsw"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("uploads", sa.Column("template_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_uploads_template_id",
        "uploads",
        "mapping_templates",
        ["template_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column("reconciliations", sa.Column("template_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_reconciliations_template_id",
        "reconciliations",
        "mapping_templates",
        ["template_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "book_invoices",
        sa.Column("ims_action", sa.String(length=16), nullable=False, server_default="pending"),
    )
    op.add_column(
        "gstr2b_invoices",
        sa.Column("ims_action", sa.String(length=16), nullable=False, server_default="pending"),
    )

    op.add_column("discrepancies", sa.Column("carried_from_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_discrepancies_carried_from_id",
        "discrepancies",
        "discrepancies",
        ["carried_from_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "agent_runs",
        sa.Column("used_fallback", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "used_fallback")
    op.drop_constraint("fk_discrepancies_carried_from_id", "discrepancies", type_="foreignkey")
    op.drop_column("discrepancies", "carried_from_id")
    op.drop_column("gstr2b_invoices", "ims_action")
    op.drop_column("book_invoices", "ims_action")
    op.drop_constraint("fk_reconciliations_template_id", "reconciliations", type_="foreignkey")
    op.drop_column("reconciliations", "template_id")
    op.drop_constraint("fk_uploads_template_id", "uploads", type_="foreignkey")
    op.drop_column("uploads", "template_id")
