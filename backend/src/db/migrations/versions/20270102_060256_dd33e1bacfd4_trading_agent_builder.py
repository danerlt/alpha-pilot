"""trading_agent_builder

Revision ID: dd33e1bacfd4
Revises: f21b3c4d5e60
Create Date: 2027-01-02 06:02:56.494017

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "dd33e1bacfd4"
down_revision: Union[str, None] = "f21b3c4d5e60"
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
        "trading_agents",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("trading_mode", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("current_version_id", sa.BigInteger(), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        *_base_columns(),
    )
    op.create_index("ix_trading_agents_trading_mode", "trading_agents", ["trading_mode"])
    op.create_index("ix_trading_agents_status", "trading_agents", ["status"])
    op.create_index("ix_trading_agents_created_by", "trading_agents", ["created_by"])

    op.create_table(
        "trading_agent_versions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("trading_mode", sa.String(length=16), nullable=False),
        sa.Column("agent_id", sa.BigInteger(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", sa.BigInteger(), nullable=True),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("thesis", sa.Text(), nullable=False),
        sa.Column("symbols", sa.JSON(), nullable=False),
        sa.Column("market_types", sa.JSON(), nullable=False),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("tools", sa.JSON(), nullable=False),
        sa.Column("capital_quota", sa.Numeric(20, 8), nullable=False),
        sa.Column("spec_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("source_draft_id", sa.BigInteger(), nullable=True),
        *_base_columns(),
        sa.UniqueConstraint("agent_id", "version_no", name="uq_trading_agent_versions_agent_version_no"),
    )
    op.create_index("ix_trading_agent_versions_trading_mode", "trading_agent_versions", ["trading_mode"])
    op.create_index("ix_trading_agent_versions_agent_id", "trading_agent_versions", ["agent_id"])
    op.create_index("ix_trading_agent_versions_spec_hash", "trading_agent_versions", ["spec_hash"])

    op.create_table(
        "trading_agent_memories",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("trading_mode", sa.String(length=16), nullable=False),
        sa.Column("agent_id", sa.BigInteger(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        *_base_columns(),
    )
    op.create_index("ix_trading_agent_memories_trading_mode", "trading_agent_memories", ["trading_mode"])
    op.create_index("ix_trading_agent_memories_agent_id", "trading_agent_memories", ["agent_id"])

    op.create_table(
        "trading_agent_drafts",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("trading_mode", sa.String(length=16), nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("agent_id", sa.BigInteger(), nullable=True),
        sa.Column("base_version_id", sa.BigInteger(), nullable=True),
        sa.Column("spec_json", sa.JSON(), nullable=False),
        sa.Column("diff_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        *_base_columns(),
    )
    op.create_index("ix_trading_agent_drafts_trading_mode", "trading_agent_drafts", ["trading_mode"])
    op.create_index("ix_trading_agent_drafts_session_id", "trading_agent_drafts", ["session_id"])
    op.create_index("ix_trading_agent_drafts_agent_id", "trading_agent_drafts", ["agent_id"])
    op.create_index("ix_trading_agent_drafts_status", "trading_agent_drafts", ["status"])

    op.create_table(
        "trading_agent_sessions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("trading_mode", sa.String(length=16), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("agent_id", sa.BigInteger(), nullable=True),
        *_base_columns(),
    )
    op.create_index("ix_trading_agent_sessions_trading_mode", "trading_agent_sessions", ["trading_mode"])
    op.create_index("ix_trading_agent_sessions_user_id", "trading_agent_sessions", ["user_id"])
    op.create_index("ix_trading_agent_sessions_agent_id", "trading_agent_sessions", ["agent_id"])

    op.create_table(
        "trading_agent_messages",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("trading_mode", sa.String(length=16), nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("draft_id", sa.BigInteger(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        *_base_columns(),
    )
    op.create_index("ix_trading_agent_messages_trading_mode", "trading_agent_messages", ["trading_mode"])
    op.create_index("ix_trading_agent_messages_session_id", "trading_agent_messages", ["session_id"])
    op.create_index("ix_trading_agent_messages_user_id", "trading_agent_messages", ["user_id"])

    op.add_column("lab_candidates", sa.Column("agent_version_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("lab_candidates", "agent_version_id")
    op.drop_index("ix_trading_agent_messages_user_id", table_name="trading_agent_messages")
    op.drop_index("ix_trading_agent_messages_session_id", table_name="trading_agent_messages")
    op.drop_index("ix_trading_agent_messages_trading_mode", table_name="trading_agent_messages")
    op.drop_table("trading_agent_messages")
    op.drop_index("ix_trading_agent_sessions_agent_id", table_name="trading_agent_sessions")
    op.drop_index("ix_trading_agent_sessions_user_id", table_name="trading_agent_sessions")
    op.drop_index("ix_trading_agent_sessions_trading_mode", table_name="trading_agent_sessions")
    op.drop_table("trading_agent_sessions")
    op.drop_index("ix_trading_agent_drafts_status", table_name="trading_agent_drafts")
    op.drop_index("ix_trading_agent_drafts_agent_id", table_name="trading_agent_drafts")
    op.drop_index("ix_trading_agent_drafts_session_id", table_name="trading_agent_drafts")
    op.drop_index("ix_trading_agent_drafts_trading_mode", table_name="trading_agent_drafts")
    op.drop_table("trading_agent_drafts")
    op.drop_index("ix_trading_agent_memories_agent_id", table_name="trading_agent_memories")
    op.drop_index("ix_trading_agent_memories_trading_mode", table_name="trading_agent_memories")
    op.drop_table("trading_agent_memories")
    op.drop_index("ix_trading_agent_versions_spec_hash", table_name="trading_agent_versions")
    op.drop_index("ix_trading_agent_versions_agent_id", table_name="trading_agent_versions")
    op.drop_index("ix_trading_agent_versions_trading_mode", table_name="trading_agent_versions")
    op.drop_table("trading_agent_versions")
    op.drop_index("ix_trading_agents_created_by", table_name="trading_agents")
    op.drop_index("ix_trading_agents_status", table_name="trading_agents")
    op.drop_index("ix_trading_agents_trading_mode", table_name="trading_agents")
    op.drop_table("trading_agents")
