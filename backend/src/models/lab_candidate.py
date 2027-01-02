from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class LabCandidate(Base):
    """策略实验室候选 (handoff 3.5): 受控进化流水线 QUEUED→SHADOW→CANARY→LIVE。"""

    __tablename__ = "lab_candidates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    trading_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="testnet")
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    params_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="QUEUED", index=True)
    shadow_run_id: Mapped[str | None] = mapped_column(String(64), index=True)
    shadow_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shadow_days_target: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    created_by: Mapped[int | None] = mapped_column(BigInteger)
    promoted_by: Mapped[int | None] = mapped_column(BigInteger)
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terminated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rollback_reason: Mapped[str | None] = mapped_column(Text)
    history_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default="pending")
    history_result: Mapped[dict | None] = mapped_column(JSON)
    history_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence_json: Mapped[dict | None] = mapped_column(JSON)
    base_version_id: Mapped[int | None] = mapped_column(BigInteger)
    applied_version_id: Mapped[int | None] = mapped_column(BigInteger)
    param_changes_json: Mapped[list | None] = mapped_column(JSON)
    sample_scope_json: Mapped[dict | None] = mapped_column(JSON)
    sample_count: Mapped[int | None] = mapped_column(Integer)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canary_scope_json: Mapped[dict | None] = mapped_column(JSON)
    canary_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agent_version_id: Mapped[int | None] = mapped_column(BigInteger)
