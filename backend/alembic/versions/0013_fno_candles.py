"""F&O-only daily candles; remove the old all-stocks daily_candles table.

- instruments.is_fno flag
- fno_daily_candles table
- drops daily_candles and instruments.candles_last_synced_date
  (the old 50-day-MA breadth feature no longer exists; its data is deleted)

Revision ID: 0013_fno_candles
Revises: 0012_nifty_candles_5min
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "0013_fno_candles"
down_revision = "0012_nifty_candles_5min"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
    op.drop_table("daily_candles")
    op.drop_column("instruments", "candles_last_synced_date")


def downgrade() -> None:
    op.add_column("instruments", sa.Column("candles_last_synced_date", sa.Date(), nullable=True))
    op.create_table(
        "daily_candles",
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
        sa.UniqueConstraint("instrument_id", "candle_date", name="uq_instrument_candle_date"),
    )
    op.drop_table("fno_daily_candles")
    op.drop_column("instruments", "is_fno")
