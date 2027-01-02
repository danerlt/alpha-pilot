from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class OnboardingState(Base):
    __tablename__ = "onboarding_states"
    __table_args__ = (UniqueConstraint("account_id", "trading_mode", name="uq_onboarding_states_account_mode"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    trading_mode: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="NOT_STARTED")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by_user_id: Mapped[int | None] = mapped_column(BigInteger)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_by_user_id: Mapped[int | None] = mapped_column(BigInteger)
    last_check_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_check_snapshot_json: Mapped[dict | None] = mapped_column(JSON)
    checklist_ack_json: Mapped[dict | None] = mapped_column(JSON)
