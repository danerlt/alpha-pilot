"""orders_add_stop_loss_take_profit

Revision ID: 4c301a7d875b
Revises: 2f5753d257a6
Create Date: 2026-12-29 13:07:08.670450

订单保存下单时止损/止盈, 供挂单对账成交后按原值建仓。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "4c301a7d875b"
down_revision: Union[str, None] = "2f5753d257a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("stop_loss", sa.Numeric(precision=20, scale=8), nullable=True))
    op.add_column("orders", sa.Column("take_profit", sa.Numeric(precision=20, scale=8), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "take_profit")
    op.drop_column("orders", "stop_loss")
