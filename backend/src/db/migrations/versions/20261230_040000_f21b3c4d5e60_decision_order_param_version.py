"""decision/order parameter_version_id for decision-time attribution

Revision ID: f21b3c4d5e60
Revises: e10a1b2c3d40
Create Date: 2026-12-30 04:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f21b3c4d5e60"
down_revision: Union[str, None] = "e10a1b2c3d40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("ai_decisions", sa.Column("parameter_version_id", sa.BigInteger(), nullable=True))
    op.add_column("orders", sa.Column("parameter_version_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "parameter_version_id")
    op.drop_column("ai_decisions", "parameter_version_id")
