"""phase1_multi_asset_futures

Revision ID: 2f5753d257a6
Revises: 99ca505e8d31
Create Date: 2026-12-29 12:51:48.935670

增量迁移：多资产/合约字段、资金费表、任务结果。不删旧列，兼容现有现货数据。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2f5753d257a6"
down_revision: Union[str, None] = "99ca505e8d31"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "funding_payments",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("trading_mode", sa.String(length=10), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("position_id", sa.BigInteger(), nullable=True),
        sa.Column("rate", sa.Numeric(precision=16, scale=10), nullable=False),
        sa.Column("payment_usdt", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("funding_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("market_type", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False, comment="记录创建时间（UTC）"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False, comment="记录最后更新时间（UTC）"),
        sa.Column("enable_flag", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False, comment="是否有效（False=禁用，业务过滤用）"),
        sa.Column("delete_flag", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False, comment="是否软删（True=已删除，物理保留）"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_funding_payments_funding_time"), "funding_payments", ["funding_time"], unique=False)
    op.create_index(op.f("ix_funding_payments_position_id"), "funding_payments", ["position_id"], unique=False)
    op.create_index(op.f("ix_funding_payments_symbol"), "funding_payments", ["symbol"], unique=False)

    op.add_column("account_snapshots", sa.Column("spot_balance_usdt", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("account_snapshots", sa.Column("futures_wallet_usdt", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("account_snapshots", sa.Column("futures_margin_used", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("account_snapshots", sa.Column("futures_unrealized_pnl", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("account_snapshots", sa.Column("total_equity_usdt", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("account_snapshots", sa.Column("funding_pnl_today", sa.Numeric(precision=20, scale=8), nullable=True))

    op.add_column("ai_decisions", sa.Column("market_type", sa.String(length=16), nullable=True))
    op.add_column("ai_decisions", sa.Column("asset_class", sa.String(length=32), nullable=True))
    op.add_column("ai_decisions", sa.Column("leverage", sa.Numeric(precision=8, scale=2), nullable=True))

    op.add_column("orders", sa.Column("market_type", sa.String(length=16), server_default="SPOT", nullable=False))
    op.add_column("orders", sa.Column("asset_class", sa.String(length=32), nullable=True))
    op.add_column("orders", sa.Column("position_side", sa.String(length=10), nullable=True))
    op.add_column("orders", sa.Column("reduce_only", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("orders", sa.Column("intent", sa.String(length=20), nullable=True))
    op.add_column("orders", sa.Column("leverage", sa.Numeric(precision=8, scale=2), nullable=True))

    op.add_column("positions", sa.Column("market_type", sa.String(length=16), server_default="SPOT", nullable=False))
    op.add_column("positions", sa.Column("asset_class", sa.String(length=32), nullable=True))
    op.add_column("positions", sa.Column("leverage", sa.Numeric(precision=8, scale=2), nullable=True))
    op.add_column("positions", sa.Column("margin_mode", sa.String(length=16), nullable=True))
    op.add_column("positions", sa.Column("margin_usdt", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("positions", sa.Column("liquidation_price", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("positions", sa.Column("position_side", sa.String(length=10), nullable=True))
    op.add_column("positions", sa.Column("mark_price", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("positions", sa.Column("close_state", sa.String(length=24), nullable=True))
    op.add_column("positions", sa.Column("close_reason", sa.String(length=32), nullable=True))

    op.add_column("risk_profiles", sa.Column("max_leverage_crypto", sa.Numeric(precision=8, scale=2), server_default="5", nullable=False))
    op.add_column("risk_profiles", sa.Column("max_leverage_stock_token", sa.Numeric(precision=8, scale=2), server_default="3", nullable=False))
    op.add_column("risk_profiles", sa.Column("default_leverage_crypto", sa.Numeric(precision=8, scale=2), server_default="3", nullable=False))
    op.add_column("risk_profiles", sa.Column("default_leverage_stock_token", sa.Numeric(precision=8, scale=2), server_default="2", nullable=False))
    op.add_column("risk_profiles", sa.Column("margin_mode_default", sa.String(length=16), server_default="ISOLATED", nullable=False))
    op.add_column("risk_profiles", sa.Column("max_futures_margin_pct", sa.Numeric(precision=5, scale=4), server_default="0.15", nullable=False))
    op.add_column("risk_profiles", sa.Column("max_futures_gross_exposure_pct", sa.Numeric(precision=5, scale=4), server_default="0.50", nullable=False))
    op.add_column("risk_profiles", sa.Column("funding_rate_open_block", sa.Numeric(precision=10, scale=6), server_default="0.001", nullable=False))

    op.add_column("symbol_configs", sa.Column("asset_class", sa.String(length=32), nullable=True, comment="CRYPTO / US_STOCK_TOKEN / HK_STOCK_TOKEN"))
    op.add_column("symbol_configs", sa.Column("market_type", sa.String(length=16), server_default="SPOT", nullable=False))
    op.add_column("symbol_configs", sa.Column("exchange_symbol", sa.String(length=32), nullable=True))
    op.add_column("symbol_configs", sa.Column("status", sa.String(length=24), server_default="TRADING", nullable=False))
    op.add_column("symbol_configs", sa.Column("corporate_action", sa.String(length=32), server_default="NONE", nullable=False))
    op.add_column("symbol_configs", sa.Column("delivery_date", sa.DateTime(timezone=True), nullable=True))
    op.add_column("symbol_configs", sa.Column("step_size", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("symbol_configs", sa.Column("tick_size", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("symbol_configs", sa.Column("min_qty", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("symbol_configs", sa.Column("min_notional", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("symbol_configs", sa.Column("max_leverage_override", sa.Numeric(precision=8, scale=2), nullable=True))
    op.add_column("symbol_configs", sa.Column("filters_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint(op.f("symbol_configs_symbol_key"), "symbol_configs", type_="unique")
    op.create_index(op.f("ix_symbol_configs_symbol"), "symbol_configs", ["symbol"], unique=False)
    op.create_unique_constraint("uq_symbol_configs_symbol_market", "symbol_configs", ["symbol", "market_type"])

    op.add_column("task_requests", sa.Column("result_json", sa.JSON(), nullable=True, comment="任务执行结果 JSON"))

    op.add_column("trades", sa.Column("market_type", sa.String(length=16), server_default="SPOT", nullable=False))
    op.add_column("trades", sa.Column("asset_class", sa.String(length=32), nullable=True))
    op.add_column("trades", sa.Column("position_side", sa.String(length=10), server_default="LONG", nullable=False))
    op.add_column("trades", sa.Column("leverage", sa.Numeric(precision=8, scale=2), nullable=True))
    op.add_column("trades", sa.Column("funding_pnl", sa.Numeric(precision=20, scale=8), nullable=True))

    # 现有现货行回填：不改变 enabled，类别可从 bootstrap 符号推断为 CRYPTO
    op.execute("UPDATE symbol_configs SET exchange_symbol = symbol WHERE exchange_symbol IS NULL")
    op.execute("UPDATE symbol_configs SET asset_class = 'CRYPTO' WHERE asset_class IS NULL")
    op.execute("UPDATE positions SET position_side = COALESCE(side, 'LONG') WHERE position_side IS NULL")
    op.execute("UPDATE positions SET asset_class = 'CRYPTO' WHERE asset_class IS NULL")
    op.execute("UPDATE orders SET position_side = 'LONG' WHERE position_side IS NULL")
    op.execute("UPDATE orders SET asset_class = 'CRYPTO' WHERE asset_class IS NULL")
    op.execute("UPDATE trades SET asset_class = 'CRYPTO' WHERE asset_class IS NULL")
    op.execute("UPDATE ai_decisions SET market_type = 'SPOT' WHERE market_type IS NULL")
    op.execute("UPDATE ai_decisions SET asset_class = 'CRYPTO' WHERE asset_class IS NULL")


def downgrade() -> None:
    op.drop_column("trades", "funding_pnl")
    op.drop_column("trades", "leverage")
    op.drop_column("trades", "position_side")
    op.drop_column("trades", "asset_class")
    op.drop_column("trades", "market_type")
    op.drop_column("task_requests", "result_json")
    op.drop_constraint("uq_symbol_configs_symbol_market", "symbol_configs", type_="unique")
    op.drop_index(op.f("ix_symbol_configs_symbol"), table_name="symbol_configs")
    op.create_unique_constraint(op.f("symbol_configs_symbol_key"), "symbol_configs", ["symbol"], postgresql_nulls_not_distinct=False)
    op.drop_column("symbol_configs", "filters_synced_at")
    op.drop_column("symbol_configs", "max_leverage_override")
    op.drop_column("symbol_configs", "min_notional")
    op.drop_column("symbol_configs", "min_qty")
    op.drop_column("symbol_configs", "tick_size")
    op.drop_column("symbol_configs", "step_size")
    op.drop_column("symbol_configs", "delivery_date")
    op.drop_column("symbol_configs", "corporate_action")
    op.drop_column("symbol_configs", "status")
    op.drop_column("symbol_configs", "exchange_symbol")
    op.drop_column("symbol_configs", "market_type")
    op.drop_column("symbol_configs", "asset_class")
    op.drop_column("risk_profiles", "funding_rate_open_block")
    op.drop_column("risk_profiles", "max_futures_gross_exposure_pct")
    op.drop_column("risk_profiles", "max_futures_margin_pct")
    op.drop_column("risk_profiles", "margin_mode_default")
    op.drop_column("risk_profiles", "default_leverage_stock_token")
    op.drop_column("risk_profiles", "default_leverage_crypto")
    op.drop_column("risk_profiles", "max_leverage_stock_token")
    op.drop_column("risk_profiles", "max_leverage_crypto")
    op.drop_column("positions", "close_reason")
    op.drop_column("positions", "close_state")
    op.drop_column("positions", "mark_price")
    op.drop_column("positions", "position_side")
    op.drop_column("positions", "liquidation_price")
    op.drop_column("positions", "margin_usdt")
    op.drop_column("positions", "margin_mode")
    op.drop_column("positions", "leverage")
    op.drop_column("positions", "asset_class")
    op.drop_column("positions", "market_type")
    op.drop_column("orders", "leverage")
    op.drop_column("orders", "intent")
    op.drop_column("orders", "reduce_only")
    op.drop_column("orders", "position_side")
    op.drop_column("orders", "asset_class")
    op.drop_column("orders", "market_type")
    op.drop_column("ai_decisions", "leverage")
    op.drop_column("ai_decisions", "asset_class")
    op.drop_column("ai_decisions", "market_type")
    op.drop_column("account_snapshots", "funding_pnl_today")
    op.drop_column("account_snapshots", "total_equity_usdt")
    op.drop_column("account_snapshots", "futures_unrealized_pnl")
    op.drop_column("account_snapshots", "futures_margin_used")
    op.drop_column("account_snapshots", "futures_wallet_usdt")
    op.drop_column("account_snapshots", "spot_balance_usdt")
    op.drop_index(op.f("ix_funding_payments_symbol"), table_name="funding_payments")
    op.drop_index(op.f("ix_funding_payments_position_id"), table_name="funding_payments")
    op.drop_index(op.f("ix_funding_payments_funding_time"), table_name="funding_payments")
    op.drop_table("funding_payments")
