"""Store two point-in-time direction forecasts per eligible close."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "f4bc283ec921"
down_revision = "e37f098a4bd1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "direction_forecasts",
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("as_of", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("replay", sa.Boolean(), nullable=False),
        sa.Column("current_state", sa.Integer(), nullable=False),
        sa.Column("probabilities5", JSONB(), nullable=False),
        sa.Column("probabilities15", JSONB(), nullable=False),
        sa.Column("actual5", sa.Integer()),
        sa.Column("actual15", sa.Integer()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade():
    op.drop_table("direction_forecasts")
