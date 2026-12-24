"""Store causal decision checkpoints and delayed outcomes."""

import sqlalchemy as sa

from alembic import op

revision = "e37f098a4bd1"
down_revision = "c2d4e6f8a1b3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "trend_minutes",
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("as_of", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        *(sa.Column(k, sa.Integer(), nullable=False) for k in ("side", "goal", "run")),
        sa.Column("z", sa.Float(), nullable=False),
        *(
            sa.Column(k, sa.Boolean(), nullable=False)
            for k in ("ready", "ended", "replay")
        ),
        sa.Column("version", sa.String(64)),
        sa.Column("p5", sa.Float()),
        sa.Column("p15", sa.Float()),
        sa.Column("survived5", sa.Boolean()),
        sa.Column("survived15", sa.Boolean()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade():
    op.drop_table("trend_minutes")
