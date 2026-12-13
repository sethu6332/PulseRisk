"""Add project code RAG and private assistant conversations.

Revision ID: c2d4e6f8a1b3
Revises: b4c7e2a91f60
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c2d4e6f8a1b3"
down_revision: str | Sequence[str] | None = "b4c7e2a91f60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_code_chunks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("source_key", sa.String(length=64), nullable=False),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column("symbol", sa.String(length=512), nullable=False),
        sa.Column("language", sa.String(length=32), nullable=False),
        sa.Column("start_line", sa.BigInteger(), nullable=False),
        sa.Column("end_line", sa.BigInteger(), nullable=False),
        sa.Column("commit_sha", sa.String(length=40), nullable=False),
        sa.Column("content", sa.String(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "embedding", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("embedding_model", sa.String(length=128), nullable=False),
        sa.Column(
            "indexed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_code_chunks")),
        sa.UniqueConstraint("source_key", name="uq_project_code_source_key"),
    )
    op.create_index(
        "ix_project_code_file_symbol",
        "project_code_chunks",
        ["file_path", "symbol"],
        unique=False,
    )
    op.create_index(
        "ix_project_code_embedding_model",
        "project_code_chunks",
        ["embedding_model"],
        unique=False,
    )
    op.create_table(
        "assistant_conversations",
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("owner_session_hash", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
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
        sa.PrimaryKeyConstraint(
            "conversation_id", name=op.f("pk_assistant_conversations")
        ),
    )
    op.create_index(
        "ix_assistant_conversations_owner_updated",
        "assistant_conversations",
        ["owner_session_hash", "updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assistant_conversations_owner_updated",
        table_name="assistant_conversations",
    )
    op.drop_table("assistant_conversations")
    op.drop_index(
        "ix_project_code_embedding_model", table_name="project_code_chunks"
    )
    op.drop_index("ix_project_code_file_symbol", table_name="project_code_chunks")
    op.drop_table("project_code_chunks")
