"""Issue #30 迁移：upgrade / downgrade / 再 upgrade。"""
from __future__ import annotations

import os

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


def _cfg(url: str) -> Config:
    cfg = Config(os.path.join(os.path.dirname(__file__), "../../src/db/alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_safety_phase3_upgrade_downgrade(pg_engine):
    url = os.environ["TEST_DATABASE_URL"]
    cfg = _cfg(url)
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    assert "onboarding_states" in tables
    assert "reconciliation_runs" in tables
    assert "reconciliation_items" in tables
    pos_cols = {c["name"] for c in insp.get_columns("positions")}
    for col in ("sl_order_id", "sl_exchange_order_id", "sl_protection_status", "sl_last_error", "sl_synced_at", "price_updated_at"):
        assert col in pos_cols
    order_cols = {c["name"] for c in insp.get_columns("orders")}
    for col in ("stop_price", "working_type", "is_protective_sl"):
        assert col in order_cols
    rp_cols = {c["name"] for c in insp.get_columns("risk_profiles")}
    for col in ("max_futures_isolated_unrealized_loss_pct", "max_spot_unrealized_loss_pct", "max_total_unrealized_loss_pct", "max_total_equity_drawdown_pct"):
        assert col in rp_cols
    command.downgrade(cfg, "4a6d3cd1d813")
    insp = inspect(engine)
    assert "onboarding_states" not in set(insp.get_table_names())
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        head = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert head == "0b88343768bd"
    engine.dispose()
