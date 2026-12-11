"""add persistent market incidents

Revision ID: a1d3c9e4b7f2
Revises: 81546959b952
Create Date: 2026-12-12 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a1d3c9e4b7f2"
down_revision: str | Sequence[str] | None = "81546959b952"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "market_incidents",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("market_type", sa.String(length=16), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("peak_alert_id", sa.BigInteger(), nullable=False),
        sa.Column("peak_calibrated_score", sa.Float(), nullable=False),
        sa.Column("severity", sa.String(length=12), nullable=False),
        sa.Column("alert_count", sa.BigInteger(), nullable=False),
        sa.Column("open", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("high", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("low", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("close", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column(
            "price_range", sa.Numeric(precision=38, scale=18), nullable=True
        ),
        sa.Column("base_volume", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("quote_volume", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("buy_volume", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("sell_volume", sa.Numeric(38, 18), nullable=True),
        sa.Column("trade_count", sa.BigInteger(), nullable=True),
        sa.Column(
            "candle_count",
            sa.BigInteger(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "peak_feature_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "detector_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("outcome_5m_return", sa.Float(), nullable=True),
        sa.Column("outcome_5m_price", sa.Numeric(38, 18), nullable=True),
        sa.Column("outcome_5m_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome_15m_return", sa.Float(), nullable=True),
        sa.Column("outcome_15m_price", sa.Numeric(38, 18), nullable=True),
        sa.Column("outcome_15m_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome_1h_return", sa.Float(), nullable=True),
        sa.Column("outcome_1h_price", sa.Numeric(38, 18), nullable=True),
        sa.Column("outcome_1h_time", sa.DateTime(timezone=True), nullable=True),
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
            "severity IN ('medium', 'high', 'critical')",
            name=op.f("ck_market_incidents_valid_severity"),
        ),
        sa.CheckConstraint(
            "alert_count > 0",
            name=op.f("ck_market_incidents_valid_alert_count"),
        ),
        sa.CheckConstraint(
            "price_range IS NULL OR price_range >= 0",
            name=op.f("ck_market_incidents_valid_price_range"),
        ),
        sa.ForeignKeyConstraint(
            ["peak_alert_id"],
            ["market_alerts.id"],
            name=op.f(
                "fk_market_incidents_peak_alert_id_market_alerts"
            ),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_incidents")),
        sa.UniqueConstraint(
            "exchange",
            "market_type",
            "symbol",
            "start_time",
            name="uq_market_incidents_identity",
        ),
    )
    op.create_index(
        "ix_market_incidents_symbol_end_time",
        "market_incidents",
        ["symbol", "end_time"],
        unique=False,
    )

    op.add_column(
        "market_alerts",
        sa.Column("incident_id", sa.BigInteger(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_market_alerts_incident_id_market_incidents"),
        "market_alerts",
        "market_incidents",
        ["incident_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_market_alerts_incident_id",
        "market_alerts",
        ["incident_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_market_alerts_incident_id", table_name="market_alerts")
    op.drop_constraint(
        op.f("fk_market_alerts_incident_id_market_incidents"),
        "market_alerts",
        type_="foreignkey",
    )
    op.drop_column("market_alerts", "incident_id")
    op.drop_index(
        "ix_market_incidents_symbol_end_time",
        table_name="market_incidents",
    )
    op.drop_table("market_incidents")
