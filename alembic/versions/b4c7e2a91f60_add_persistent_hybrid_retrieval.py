"""add persistent hybrid retrieval index

Revision ID: b4c7e2a91f60
Revises: a1d3c9e4b7f2
Create Date: 2026-12-12 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b4c7e2a91f60"
down_revision: str | Sequence[str] | None = "a1d3c9e4b7f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "historical_knowledge_chunks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("source_key", sa.String(length=512), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=True),
        sa.Column("incident_id", sa.BigInteger(), nullable=True),
        sa.Column("document_path", sa.String(length=512), nullable=True),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("chunk_index", sa.BigInteger(), nullable=False),
        sa.Column("content", sa.String(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "embedding",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("embedding_model", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_type IN ('incident', 'document')",
            name=op.f("ck_historical_knowledge_chunks_valid_source_type"),
        ),
        sa.CheckConstraint(
            "(source_type = 'incident' AND incident_id IS NOT NULL "
            "AND document_path IS NULL AND symbol IS NOT NULL) OR "
            "(source_type = 'document' AND incident_id IS NULL "
            "AND document_path IS NOT NULL AND symbol IS NULL)",
            name=op.f("ck_historical_knowledge_chunks_valid_source_reference"),
        ),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["market_incidents.id"],
            name=op.f(
                "fk_historical_knowledge_chunks_incident_id_market_incidents"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_historical_knowledge_chunks"),
        ),
        sa.UniqueConstraint(
            "source_key",
            name="uq_historical_knowledge_source_key",
        ),
    )
    op.create_index(
        "ix_historical_knowledge_symbol_source",
        "historical_knowledge_chunks",
        ["symbol", "source_type", "source_timestamp"],
        unique=False,
    )
    op.create_index(
        "ix_historical_knowledge_document_path",
        "historical_knowledge_chunks",
        ["document_path"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_historical_knowledge_document_path",
        table_name="historical_knowledge_chunks",
    )
    op.drop_index(
        "ix_historical_knowledge_symbol_source",
        table_name="historical_knowledge_chunks",
    )
    op.drop_table("historical_knowledge_chunks")
