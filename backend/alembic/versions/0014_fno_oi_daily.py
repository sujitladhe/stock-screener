"""Market Breadth rebuilt on daily F&O open interest.

- creates fno_oi_daily (one row per stock per day)
- removes the old breadth data: fno_daily_candles and instruments.is_fno

Revision ID: 0014_fno_oi_daily
Revises: 0013_fno_candles
Create Date: 2026-12-25
"""
from alembic import op
import sqlalchemy as sa

revision = "0014_fno_oi_daily"
down_revision = "0013_fno_candles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fno_oi_daily",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trade_date", sa.Date(), nullable=False, index=True),
        sa.Column("trading_symbol", sa.String(), nullable=False),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("spot", sa.Numeric(), nullable=False),
        sa.Column("atm_strike", sa.Numeric(), nullable=False),
        sa.Column("total_call_oi", sa.BigInteger(), nullable=False),
        sa.Column("total_put_oi", sa.BigInteger(), nullable=False),
        sa.Column("diff_pct", sa.Numeric(), nullable=True),
        sa.Column("resistance_strike", sa.Numeric(), nullable=True),
        sa.Column("resistance_oi", sa.BigInteger(), nullable=True),
        sa.Column("support_strike", sa.Numeric(), nullable=True),
        sa.Column("support_oi", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.UniqueConstraint("trade_date", "trading_symbol", name="uq_fno_oi_date_symbol"),
    )
    op.drop_table("fno_daily_candles")
    op.drop_column("instruments", "is_fno")


def downgrade() -> None:
    op.add_column("instruments", sa.Column("is_fno", sa.Boolean(), nullable=False, server_default="false"))
    op.create_table(
        "fno_daily_candles",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("instrument_id", sa.Integer(), nullable=False, index=True),
        sa.Column("trading_symbol", sa.String(), nullable=False, index=True),
        sa.Column("candle_date", sa.Date(), nullable=False, index=True),
        sa.Column("open", sa.Numeric(), nullable=False),
        sa.Column("high", sa.Numeric(), nullable=False),
        sa.Column("low", sa.Numeric(), nullable=False),
        sa.Column("close", sa.Numeric(), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.UniqueConstraint("instrument_id", "candle_date", name="uq_fno_instrument_candle_date"),
    )
    op.drop_table("fno_oi_daily")
