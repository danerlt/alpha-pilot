"""Pause / resume / degrade / auto-rollback for trader self-evolution."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models.account import AccountSnapshot
from src.models.account_entity import RiskProfile
from src.models.audit_log import AuditLog
from src.models.lab_candidate import LabCandidate
from src.models.trade import Trade
from src.services.events.outbox import OutboxWriter
from src.services.lab.candidate_proposer import CandidateProposer
from src.services.lab.evolution_config import get_state_row, get_thresholds, upsert_state
from src.services.lab.historical_validator import HistoricalValidator
from src.services.lab.lab_service import LabService
from src.services.lab.parameter_version_service import ParameterVersionService

logger = logging.getLogger(__name__)


class EvolutionController:
    def __init__(self, session: Session, outbox: OutboxWriter | None = None):
        self._session = session
        self._outbox = outbox
        self._lab = LabService(session, outbox=outbox)
        self._versions = ParameterVersionService(session)

    def status(self, *, trading_mode: str) -> dict:
        paused = self.is_paused(trading_mode)
        paused_at = get_state_row(self._session, trading_mode, "paused_at")
        paused_by = get_state_row(self._session, trading_mode, "paused_by")
        pause_reason = get_state_row(self._session, trading_mode, "pause_reason")
        last_cycle_at = get_state_row(self._session, trading_mode, "last_cycle_at")
        last_cycle_result = get_state_row(self._session, trading_mode, "last_cycle_result")
        return {
            "state": "paused" if paused else "running",
            "paused_at": paused_at.value_json if paused_at else None,
            "paused_by": paused_by.value_json if paused_by else None,
            "pause_reason": pause_reason.value_json if pause_reason else None,
            "last_cycle_at": last_cycle_at.value_json if last_cycle_at else None,
            "last_cycle_result": last_cycle_result.value_json if last_cycle_result else None,
            "trading_mode": trading_mode,
        }

    def is_paused(self, trading_mode: str) -> bool:
        row = get_state_row(self._session, trading_mode, "paused")
        return bool(row.value_json) if row is not None else False

    def pause(self, *, trading_mode: str, user_id: int, reason: str) -> dict:
        now = datetime.now(tz=timezone.utc).isoformat()
        upsert_state(self._session, trading_mode, "paused", True)
        upsert_state(self._session, trading_mode, "paused_at", now)
        upsert_state(self._session, trading_mode, "paused_by", "system" if user_id == 0 else str(user_id))
        upsert_state(self._session, trading_mode, "pause_reason", reason)
        self._audit(trading_mode, "evolution_pause", user_id, reason)
        self._session.commit()
        return self.status(trading_mode=trading_mode)

    def resume(self, *, trading_mode: str, user_id: int, reason: str) -> dict:
        upsert_state(self._session, trading_mode, "paused", False)
        upsert_state(self._session, trading_mode, "paused_at", None)
        upsert_state(self._session, trading_mode, "paused_by", None)
        upsert_state(self._session, trading_mode, "pause_reason", None)
        self._audit(trading_mode, "evolution_resume", user_id, reason)
        self._session.commit()
        return self.status(trading_mode=trading_mode)

    def run_cycle(self, *, trading_mode: str) -> dict:
        if self.is_paused(trading_mode):
            return {"ran": False, "reason": "paused"}
        try:
            self._validate_pending(trading_mode)
            result = CandidateProposer(self._session, self._lab).maybe_run(trading_mode=trading_mode)
            self.check_auto_rollback(trading_mode=trading_mode)
            self._session.commit()
            return result
        except Exception as exc:  # noqa: BLE001
            logger.exception("evolution cycle failed trading_mode=%s", trading_mode)
            self.degrade(trading_mode=trading_mode, reason=f"learning_pipeline_failed:{exc}")
            return {"ran": True, "result": "failed", "reason": str(exc)}

    def degrade(self, *, trading_mode: str, reason: str) -> None:
        live = self._versions.current_live(trading_mode)
        if live is not None and live.previous_version_id:
            self._lab.rollback_version(
                trading_mode=trading_mode, slot="live", target_version_id=None,
                reason=reason, user_id=0, trigger_source="auto_rollback",
            )
        else:
            from src.services.lab.evolution_config import get_thresholds

            thresholds = get_thresholds(self._session, trading_mode)
            upsert_state(self._session, trading_mode, "current_live_version_id", None)
            upsert_state(self._session, trading_mode, "degrade_size_scale_mult", float(thresholds["degrade_size_scale_mult"]))
        self.pause(trading_mode=trading_mode, user_id=0, reason=reason)
        self._audit(trading_mode, "evolution_degrade", 0, reason)
        self._session.commit()

    def check_auto_rollback(self, *, trading_mode: str, account_id: int = 1) -> int:
        thresholds = get_thresholds(self._session, trading_mode)
        snap = (
            self._session.execute(
                select(AccountSnapshot)
                .where(AccountSnapshot.trading_mode == trading_mode)
                .where(AccountSnapshot.account_id == account_id)
                .order_by(AccountSnapshot.snapshot_at.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        profile = (
            self._session.execute(
                select(RiskProfile)
                .where(RiskProfile.account_id == account_id)
                .where(RiskProfile.active.is_(True))
                .order_by(RiskProfile.version.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        rolled = 0
        if snap is not None and profile is not None:
            daily_pnl_pct = float(snap.daily_pnl_pct)
            cap = float(profile.max_daily_loss_pct) * float(thresholds["rollback_daily_loss_fraction"])
            if daily_pnl_pct <= -cap:
                rolled += self._rollback_active_slots(trading_mode, f"daily_loss:{daily_pnl_pct:.4f}<=-{cap:.4f}")
        rolled += self._rollback_underperforming(trading_mode, profile, thresholds)
        return rolled

    def _rollback_underperforming(self, trading_mode: str, profile: RiskProfile | None, thresholds: dict) -> int:
        window = datetime.now(tz=timezone.utc) - timedelta(days=int(thresholds["rollback_window_days"]))
        cap = float(profile.max_daily_loss_pct) if profile is not None else 0.03
        gap = cap * float(thresholds["rollback_underperform_fraction"])
        count = 0
        for slot, version in (("canary", self._versions.current_canary(trading_mode)), ("live", self._versions.current_live(trading_mode))):
            if version is None or version.applied_at is None:
                continue
            trades = list(
                self._session.execute(
                    select(Trade)
                    .where(Trade.trading_mode == trading_mode)
                    .where(Trade.parameter_version_id == version.id)
                    .where(Trade.closed_at >= window)
                )
                .scalars()
            )
            if not trades:
                continue
            version_net = sum(float(t.pnl_pct or 0) for t in trades)
            baseline_trades = list(
                self._session.execute(
                    select(Trade)
                    .where(Trade.trading_mode == trading_mode)
                    .where(Trade.closed_at < version.applied_at)
                    .order_by(Trade.closed_at.desc())
                    .limit(max(len(trades), 10))
                )
                .scalars()
            )
            baseline_net = sum(float(t.pnl_pct or 0) for t in baseline_trades) if baseline_trades else 0.0
            if version_net < baseline_net and (baseline_net - version_net) >= gap:
                self._lab.rollback_version(
                    trading_mode=trading_mode, slot=slot, target_version_id=None,
                    reason=f"version_underperform:{version_net:.4f}<{baseline_net:.4f}",
                    user_id=0, trigger_source="auto_rollback",
                )
                count += 1
        return count

    def _rollback_active_slots(self, trading_mode: str, reason: str) -> int:
        count = 0
        if self._versions.current_canary(trading_mode) is not None:
            self._lab.rollback_version(
                trading_mode=trading_mode, slot="canary", target_version_id=None,
                reason=reason, user_id=0, trigger_source="auto_rollback",
            )
            count += 1
        if self._versions.current_live(trading_mode) is not None:
            self._lab.rollback_version(
                trading_mode=trading_mode, slot="live", target_version_id=None,
                reason=reason, user_id=0, trigger_source="auto_rollback",
            )
            count += 1
        return count

    def _validate_pending(self, trading_mode: str) -> None:
        rows = list(
            self._session.execute(
                select(LabCandidate)
                .where(LabCandidate.trading_mode == trading_mode)
                .where(LabCandidate.stage == "QUEUED")
                .where(LabCandidate.history_status.in_(["pending", "running"]))
            )
            .scalars()
        )
        validator = HistoricalValidator(self._session)
        for row in rows:
            row.history_status = "running"
            self._session.flush()
            validator.validate(row)

    def _audit(self, trading_mode: str, action: str, user_id: int, reason: str) -> None:
        self._session.add(AuditLog(
            account_id=1, user_id=user_id, action=action,
            resource_type="evolution", resource_id=trading_mode,
            after_json={"reason": reason, "trading_mode": trading_mode},
        ))
        self._session.flush()
