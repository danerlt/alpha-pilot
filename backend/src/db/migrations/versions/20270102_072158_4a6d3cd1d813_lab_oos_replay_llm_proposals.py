"""lab_oos_replay_llm_proposals

Revision ID: 4a6d3cd1d813
Revises: dd33e1bacfd4
Create Date: 2027-01-02 07:21:58.757985

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4a6d3cd1d813"
down_revision: Union[str, None] = "dd33e1bacfd4"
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
        "lab_backtest_runs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("trading_mode", sa.String(length=16), nullable=False),
        sa.Column("owner_user_id", sa.BigInteger(), nullable=True),
        sa.Column("candidate_id", sa.BigInteger(), nullable=True),
        sa.Column("agent_version_id", sa.BigInteger(), nullable=True),
        sa.Column("symbols_json", sa.JSON(), nullable=False),
        sa.Column("market_types_json", sa.JSON(), nullable=False),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("params_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("baseline_params_json", sa.JSON(), nullable=False),
        sa.Column("thresholds_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("is_window_json", sa.JSON(), nullable=True),
        sa.Column("oos_window_json", sa.JSON(), nullable=True),
        sa.Column("is_metrics_json", sa.JSON(), nullable=True),
        sa.Column("oos_metrics_json", sa.JSON(), nullable=True),
        sa.Column("baseline_oos_metrics_json", sa.JSON(), nullable=True),
        sa.Column("per_slice_results_json", sa.JSON(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("evaluation_scope", sa.String(length=64), nullable=False),
        sa.Column("survivorship_note", sa.Text(), nullable=True),
        sa.Column("evidence_limitations_json", sa.JSON(), nullable=True),
        sa.Column("candles_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("code_commit_sha", sa.String(length=64), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        *_base_columns(),
    )
    op.create_index("ix_lab_backtest_runs_trading_mode", "lab_backtest_runs", ["trading_mode"])
    op.create_index("ix_lab_backtest_runs_owner_user_id", "lab_backtest_runs", ["owner_user_id"])
    op.create_index("ix_lab_backtest_runs_mode_candidate", "lab_backtest_runs", ["trading_mode", "candidate_id"])
    op.create_index("ix_lab_backtest_runs_mode_agent_version", "lab_backtest_runs", ["trading_mode", "agent_version_id"])
    op.create_index("ix_lab_backtest_runs_mode_owner", "lab_backtest_runs", ["trading_mode", "owner_user_id"])

    op.create_table(
        "trading_agent_proposals",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("trading_mode", sa.String(length=16), nullable=False),
        sa.Column("owner_user_id", sa.BigInteger(), nullable=False),
        sa.Column("agent_id", sa.BigInteger(), nullable=False),
        sa.Column("base_version_id", sa.BigInteger(), nullable=False),
        sa.Column("source_backtest_run_id", sa.BigInteger(), nullable=True),
        sa.Column("source_candidate_id", sa.BigInteger(), nullable=True),
        sa.Column("evidence_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("llm_invocation_id", sa.BigInteger(), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("proposed_spec_json", sa.JSON(), nullable=False),
        sa.Column("spec_diff_json", sa.JSON(), nullable=False),
        sa.Column("proposed_params_json", sa.JSON(), nullable=False),
        sa.Column("params_diff_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("saved_version_id", sa.BigInteger(), nullable=True),
        sa.Column("submitted_candidate_id", sa.BigInteger(), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
    )
    op.create_index("ix_trading_agent_proposals_trading_mode", "trading_agent_proposals", ["trading_mode"])
    op.create_index("ix_trading_agent_proposals_owner_user_id", "trading_agent_proposals", ["owner_user_id"])
    op.create_index("ix_trading_agent_proposals_agent_id", "trading_agent_proposals", ["agent_id"])
    op.create_index("ix_trading_agent_proposals_status", "trading_agent_proposals", ["status"])
    op.create_index("ix_trading_agent_proposals_mode_agent_status", "trading_agent_proposals", ["trading_mode", "agent_id", "status"])
    op.create_index("ix_trading_agent_proposals_mode_owner", "trading_agent_proposals", ["trading_mode", "owner_user_id"])

    op.add_column("trading_agent_versions", sa.Column("source_proposal_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("trading_agent_versions", "source_proposal_id")
    op.drop_index("ix_trading_agent_proposals_mode_owner", table_name="trading_agent_proposals")
    op.drop_index("ix_trading_agent_proposals_mode_agent_status", table_name="trading_agent_proposals")
    op.drop_index("ix_trading_agent_proposals_status", table_name="trading_agent_proposals")
    op.drop_index("ix_trading_agent_proposals_agent_id", table_name="trading_agent_proposals")
    op.drop_index("ix_trading_agent_proposals_owner_user_id", table_name="trading_agent_proposals")
    op.drop_index("ix_trading_agent_proposals_trading_mode", table_name="trading_agent_proposals")
    op.drop_table("trading_agent_proposals")
    op.drop_index("ix_lab_backtest_runs_mode_owner", table_name="lab_backtest_runs")
    op.drop_index("ix_lab_backtest_runs_mode_agent_version", table_name="lab_backtest_runs")
    op.drop_index("ix_lab_backtest_runs_mode_candidate", table_name="lab_backtest_runs")
    op.drop_index("ix_lab_backtest_runs_owner_user_id", table_name="lab_backtest_runs")
    op.drop_index("ix_lab_backtest_runs_trading_mode", table_name="lab_backtest_runs")
    op.drop_table("lab_backtest_runs")
