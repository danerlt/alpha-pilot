"""safety_onboarding_reconcile_upnl_stoploss

Revision ID: 0b88343768bd
Revises: 4a6d3cd1d813
Create Date: 2027-01-02 09:53:34.949403

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0b88343768bd"
down_revision: Union[str, None] = "4a6d3cd1d813"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("enable_flag", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
        sa.Column("delete_flag", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "onboarding_states",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("account_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("trading_mode", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="NOT_STARTED"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("last_check_passed", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("last_check_snapshot_json", sa.JSON(), nullable=True),
        sa.Column("checklist_ack_json", sa.JSON(), nullable=True),
        *_base_columns(),
        sa.UniqueConstraint("account_id", "trading_mode", name="uq_onboarding_states_account_mode"),
    )

    op.create_table(
        "reconciliation_runs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("account_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("trading_mode", sa.String(length=10), nullable=False),
        sa.Column("trigger_source", sa.String(length=20), nullable=False),
        sa.Column("triggered_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="NONE"),
        sa.Column("discrepancy_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("critical_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("summary_json", sa.JSON(), nullable=True),
        sa.Column("resolved", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column("resolved_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolve_reason", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        *_base_columns(),
    )
    op.create_index("ix_reconciliation_runs_mode_started", "reconciliation_runs", ["account_id", "trading_mode", "started_at"])
    op.create_index("ix_reconciliation_runs_mode_unresolved", "reconciliation_runs", ["account_id", "trading_mode", "severity", "resolved"])

    op.create_table(
        "reconciliation_items",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("trading_mode", sa.String(length=10), nullable=False),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("market_type", sa.String(length=16), nullable=False),
        sa.Column("discrepancy_type", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("local_snapshot_json", sa.JSON(), nullable=True),
        sa.Column("exchange_snapshot_json", sa.JSON(), nullable=True),
        sa.Column("delta_qty", sa.Numeric(20, 8), nullable=True),
        sa.Column("delta_notional_usdt", sa.Numeric(20, 8), nullable=True),
        sa.Column("auto_action", sa.String(length=32), nullable=False, server_default="NONE"),
        sa.Column("detail", sa.String(length=500), nullable=False),
        *_base_columns(),
    )
    op.create_index("ix_reconciliation_items_run_id", "reconciliation_items", ["run_id"])
    op.create_index("ix_reconciliation_items_run_sev", "reconciliation_items", ["run_id", "severity"])
    op.create_index("ix_reconciliation_items_mode_sym", "reconciliation_items", ["account_id", "trading_mode", "symbol"])

    op.add_column("risk_profiles", sa.Column("max_futures_isolated_unrealized_loss_pct", sa.Numeric(5, 4), nullable=False, server_default="0.3000"))
    op.add_column("risk_profiles", sa.Column("max_spot_unrealized_loss_pct", sa.Numeric(5, 4), nullable=False, server_default="0.0800"))
    op.add_column("risk_profiles", sa.Column("max_total_unrealized_loss_pct", sa.Numeric(5, 4), nullable=False, server_default="0.0300"))
    op.add_column("risk_profiles", sa.Column("max_total_equity_drawdown_pct", sa.Numeric(5, 4), nullable=False, server_default="0.0500"))

    op.add_column("positions", sa.Column("sl_order_id", sa.BigInteger(), nullable=True))
    op.add_column("positions", sa.Column("sl_exchange_order_id", sa.String(length=50), nullable=True))
    op.add_column("positions", sa.Column("sl_protection_status", sa.String(length=24), nullable=False, server_default="PENDING"))
    op.add_column("positions", sa.Column("sl_last_error", sa.String(length=500), nullable=True))
    op.add_column("positions", sa.Column("sl_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("positions", sa.Column("price_updated_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("orders", sa.Column("stop_price", sa.Numeric(20, 8), nullable=True))
    op.add_column("orders", sa.Column("working_type", sa.String(length=16), nullable=True))
    op.add_column("orders", sa.Column("is_protective_sl", sa.Boolean(), nullable=False, server_default=sa.text("false")))


def downgrade() -> None:
    op.drop_column("orders", "is_protective_sl")
    op.drop_column("orders", "working_type")
    op.drop_column("orders", "stop_price")
    op.drop_column("positions", "price_updated_at")
    op.drop_column("positions", "sl_synced_at")
    op.drop_column("positions", "sl_last_error")
    op.drop_column("positions", "sl_protection_status")
    op.drop_column("positions", "sl_exchange_order_id")
    op.drop_column("positions", "sl_order_id")
    op.drop_column("risk_profiles", "max_total_equity_drawdown_pct")
    op.drop_column("risk_profiles", "max_total_unrealized_loss_pct")
    op.drop_column("risk_profiles", "max_spot_unrealized_loss_pct")
    op.drop_column("risk_profiles", "max_futures_isolated_unrealized_loss_pct")
    op.drop_index("ix_reconciliation_items_mode_sym", table_name="reconciliation_items", if_exists=True)
    op.drop_index("ix_reconciliation_items_run_sev", table_name="reconciliation_items", if_exists=True)
    op.drop_index("ix_reconciliation_items_run_id", table_name="reconciliation_items", if_exists=True)
    op.drop_table("reconciliation_items")
    op.drop_index("ix_reconciliation_runs_mode_unresolved", table_name="reconciliation_runs", if_exists=True)
    op.drop_index("ix_reconciliation_runs_mode_started", table_name="reconciliation_runs", if_exists=True)
    op.drop_table("reconciliation_runs")
    op.drop_table("onboarding_states")
