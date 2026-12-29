"""candles_add_market_type

Revision ID: c8a1d4e90b21
Revises: 4c301a7d875b
Create Date: 2026-12-29 13:38:00.000000

K 线按 market_type 区分现货与永续, 兼容旧数据默认 SPOT。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c8a1d4e90b21"
down_revision: Union[str, None] = "4c301a7d875b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("candles", sa.Column("market_type", sa.String(length=16), nullable=False, server_default="SPOT"))
    op.drop_index("ix_candles_symbol_timeframe_open_time", table_name="candles")
    op.create_index(
        "ix_candles_symbol_market_timeframe_open_time",
        "candles",
        ["symbol", "market_type", "timeframe", "open_time"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_candles_symbol_market_timeframe_open_time", table_name="candles")
    op.create_index(
        "ix_candles_symbol_timeframe_open_time",
        "candles",
        ["symbol", "timeframe", "open_time"],
        unique=True,
    )
    op.drop_column("candles", "market_type")
