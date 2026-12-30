"""trader self-evolution schema (issue #10 / #13, contract v1)

Revision ID: e10a1b2c3d40
Revises: d91e2f70ab33
Create Date: 2026-12-30 03:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e10a1b2c3d40"
down_revision: Union[str, None] = "d91e2f70ab33"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("lab_candidates", sa.Column("history_status", sa.String(length=20), nullable=False, server_default="pending"))
    op.add_column("lab_candidates", sa.Column("history_result", sa.JSON(), nullable=True))
    op.add_column("lab_candidates", sa.Column("history_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("lab_candidates", sa.Column("evidence_json", sa.JSON(), nullable=True))
    op.add_column("lab_candidates", sa.Column("base_version_id", sa.BigInteger(), nullable=True))
    op.add_column("lab_candidates", sa.Column("applied_version_id", sa.BigInteger(), nullable=True))
    op.add_column("lab_candidates", sa.Column("param_changes_json", sa.JSON(), nullable=True))
    op.add_column("lab_candidates", sa.Column("sample_scope_json", sa.JSON(), nullable=True))
    op.add_column("lab_candidates", sa.Column("sample_count", sa.Integer(), nullable=True))
    op.add_column("lab_candidates", sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("lab_candidates", sa.Column("canary_scope_json", sa.JSON(), nullable=True))
    op.add_column("lab_candidates", sa.Column("canary_started_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("parameter_versions", sa.Column("trading_mode", sa.String(length=10), nullable=True))
    op.execute("UPDATE parameter_versions SET trading_mode = 'testnet' WHERE trading_mode IS NULL")
    op.alter_column("parameter_versions", "trading_mode", existing_type=sa.String(length=10), nullable=False)
    op.add_column("parameter_versions", sa.Column("slot", sa.String(length=10), nullable=True))
    op.add_column("parameter_versions", sa.Column("previous_version_id", sa.BigInteger(), nullable=True))
    op.add_column("parameter_versions", sa.Column("trigger_source", sa.String(length=40), nullable=True))
    op.add_column("parameter_versions", sa.Column("approved_by", sa.String(length=40), nullable=True))
    op.add_column("parameter_versions", sa.Column("canary_scope_json", sa.JSON(), nullable=True))
    op.create_index("ix_parameter_versions_trading_mode", "parameter_versions", ["trading_mode"])

    op.add_column("experience_store", sa.Column("regime_at_close", sa.String(length=20), nullable=True))
    op.add_column("experience_store", sa.Column("reasoning_text", sa.String(length=4000), nullable=True))
    op.add_column("experience_store", sa.Column("reasoning_missing", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")))
    op.add_column("experience_store", sa.Column("market_type", sa.String(length=16), nullable=True))
    op.add_column("experience_store", sa.Column("asset_class", sa.String(length=32), nullable=True))
    op.add_column("experience_store", sa.Column("position_side", sa.String(length=10), nullable=True))
    op.add_column("experience_store", sa.Column("parameter_version_id", sa.BigInteger(), nullable=True))
    op.add_column("experience_store", sa.Column("funding_fee_pnl", sa.Numeric(20, 8), nullable=True))
    op.add_column("experience_store", sa.Column("decision_id", sa.BigInteger(), nullable=True))
    op.add_column("experience_store", sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("experience_store", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("trades", sa.Column("parameter_version_id", sa.BigInteger(), nullable=True))
    op.add_column("positions", sa.Column("parameter_version_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("positions", "parameter_version_id")
    op.drop_column("trades", "parameter_version_id")
    op.drop_column("experience_store", "closed_at")
    op.drop_column("experience_store", "opened_at")
    op.drop_column("experience_store", "decision_id")
    op.drop_column("experience_store", "funding_fee_pnl")
    op.drop_column("experience_store", "parameter_version_id")
    op.drop_column("experience_store", "position_side")
    op.drop_column("experience_store", "asset_class")
    op.drop_column("experience_store", "market_type")
    op.drop_column("experience_store", "reasoning_missing")
    op.drop_column("experience_store", "reasoning_text")
    op.drop_column("experience_store", "regime_at_close")
    op.drop_index("ix_parameter_versions_trading_mode", table_name="parameter_versions")
    op.drop_column("parameter_versions", "canary_scope_json")
    op.drop_column("parameter_versions", "approved_by")
    op.drop_column("parameter_versions", "trigger_source")
    op.drop_column("parameter_versions", "previous_version_id")
    op.drop_column("parameter_versions", "slot")
    op.drop_column("parameter_versions", "trading_mode")
    op.drop_column("lab_candidates", "canary_started_at")
    op.drop_column("lab_candidates", "canary_scope_json")
    op.drop_column("lab_candidates", "generated_at")
    op.drop_column("lab_candidates", "sample_count")
    op.drop_column("lab_candidates", "sample_scope_json")
    op.drop_column("lab_candidates", "param_changes_json")
    op.drop_column("lab_candidates", "applied_version_id")
    op.drop_column("lab_candidates", "base_version_id")
    op.drop_column("lab_candidates", "evidence_json")
    op.drop_column("lab_candidates", "history_checked_at")
    op.drop_column("lab_candidates", "history_result")
    op.drop_column("lab_candidates", "history_status")
