"""实验室历史行情回放留痕。失败记录同样落库，供审计与提案证据引用。"""
from __future__ import annotations

from sqlalchemy import JSON, BigInteger, Boolean, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class LabBacktestRun(Base):
    """一次确定性 K 线回放。只读试跑与正式 history_validate 都会写入本表。"""

    __tablename__ = "lab_backtest_runs"
    __table_args__ = (
        Index("ix_lab_backtest_runs_mode_candidate", "trading_mode", "candidate_id"),
        Index("ix_lab_backtest_runs_mode_agent_version", "trading_mode", "agent_version_id"),
        Index("ix_lab_backtest_runs_mode_owner", "trading_mode", "owner_user_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(nullable=False, default=1)
    trading_mode: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    owner_user_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    candidate_id: Mapped[int | None] = mapped_column(BigInteger)
    agent_version_id: Mapped[int | None] = mapped_column(BigInteger)
    symbols_json: Mapped[list] = mapped_column(JSON, nullable=False)
    market_types_json: Mapped[list] = mapped_column(JSON, nullable=False)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    params_snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    baseline_params_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    thresholds_snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    is_window_json: Mapped[dict | None] = mapped_column(JSON)
    oos_window_json: Mapped[dict | None] = mapped_column(JSON)
    is_metrics_json: Mapped[dict | None] = mapped_column(JSON)
    oos_metrics_json: Mapped[dict | None] = mapped_column(JSON)
    baseline_oos_metrics_json: Mapped[dict | None] = mapped_column(JSON)
    per_slice_results_json: Mapped[list | None] = mapped_column(JSON)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    evaluation_scope: Mapped[str] = mapped_column(String(64), nullable=False, default="params_only_prompt_not_replayed")
    survivorship_note: Mapped[str | None] = mapped_column(Text)
    evidence_limitations_json: Mapped[list | None] = mapped_column(JSON)
    candles_fingerprint: Mapped[str | None] = mapped_column(String(64))
    code_commit_sha: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[int | None] = mapped_column(BigInteger)
