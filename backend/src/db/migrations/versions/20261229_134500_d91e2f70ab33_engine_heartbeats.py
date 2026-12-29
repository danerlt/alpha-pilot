"""engine_heartbeats

Revision ID: d91e2f70ab33
Revises: c8a1d4e90b21
Create Date: 2026-12-29 13:45:00.000000

G-12 调度器心跳按 trading_mode 持久化。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d91e2f70ab33"
down_revision: Union[str, None] = "c8a1d4e90b21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "engine_heartbeats",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("trading_mode", sa.String(length=10), nullable=False),
        sa.Column("grace_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("position_monitor_last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("strategy_loop_last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("strategy_loop_last_result", sa.String(length=32), nullable=True),
        sa.Column("last_engine_status", sa.String(length=16), nullable=True),
        sa.Column("unavailable_alert_open", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("enable_flag", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column("delete_flag", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_mode", name="uq_engine_heartbeats_trading_mode"),
    )


def downgrade() -> None:
    op.drop_table("engine_heartbeats")
