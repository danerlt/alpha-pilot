"""LabService — 策略实验室候选生命周期 + 自进化门禁与版本生效。

受控进化流水线: QUEUED → SHADOW → CANARY → LIVE
                          ↘ RETIRED (terminate)   CANARY/LIVE ↘ ROLLED_BACK

历史验证是 QUEUED 门禁，不是新 stage。CANARY 只登记灰度版本，不替换上线版本。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.cruds.lab_candidate_crud import lab_candidate_crud
from src.models.audit_log import AuditLog
from src.models.lab_candidate import LabCandidate
from src.models.shadow import ShadowDecision, ShadowEvaluation
from src.models.symbol_config import SymbolConfig
from src.models.trade import Trade
from src.services.events.contracts import LabUpdate
from src.services.events.outbox import OutboxWriter
from src.services.lab.evolution_config import get_thresholds
from src.services.lab.lab_backtest_service import LabBacktestService
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.whitelist import merge_params, param_changes, validate_candidate_params

logger = logging.getLogger(__name__)


class LabService:
    def __init__(self, session: Session, outbox: Optional[OutboxWriter] = None):
        self._session = session
        self._outbox = outbox
        self._versions = ParameterVersionService(session)

    def submit(
        self, *, name: str, description: str | None, params: dict,
        trading_mode: str, user_id: int, source: str = "manual",
        shadow_days_target: int = 14, sample_scope: dict | None = None,
        sample_count: int | None = None, agent_version_id: int | None = None,
    ) -> LabCandidate:
        clean = validate_candidate_params(params)
        live = self._versions.current_live(trading_mode)
        base_params = self._versions.live_params(trading_mode)
        now = datetime.now(tz=timezone.utc)
        row = lab_candidate_crud.add(
            self._session,
            trading_mode=trading_mode, name=name, description=description,
            source=source, params_json=clean, stage="QUEUED",
            shadow_days_target=shadow_days_target, created_by=user_id,
            history_status="pending",
            base_version_id=live.id if live is not None else None,
            param_changes_json=param_changes(base_params, merge_params(base_params, clean)),
            sample_scope_json=sample_scope,
            sample_count=sample_count,
            generated_at=now,
            agent_version_id=agent_version_id,
        )
        self._audit_and_emit(row, action="lab_submit", user_id=user_id)
        self._session.flush()
        self.history_validate(candidate_id=row.id, user_id=user_id, trading_mode=trading_mode, commit=False)
        self._session.commit()
        self._session.refresh(row)
        return row

    def history_validate(
        self, *, candidate_id: int, user_id: int, trading_mode: str, commit: bool = True,
    ) -> LabCandidate:
        row = self._get_checked(candidate_id, trading_mode)
        if row.stage != "QUEUED":
            raise ServiceException(
                f"候选 stage={row.stage}, 仅 QUEUED 可做历史验证",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "history_validation_required"},
            )
        row.history_status = "running"
        self._session.flush()
        LabBacktestService(self._session).validate_candidate(row, user_id=user_id)
        action = "lab_history_pass" if row.history_status == "passed" else "lab_history_fail"
        self._audit_and_emit(row, action=action, user_id=user_id, reason=(row.history_result or {}).get("reason") or "")
        if commit:
            self._session.commit()
            self._session.refresh(row)
        return row

    def start_shadow(self, *, candidate_id: int, user_id: int, trading_mode: str) -> LabCandidate:
        row = self._get_checked(candidate_id, trading_mode)
        if row.stage != "QUEUED":
            raise ServiceException(f"候选 stage={row.stage}, 仅 QUEUED 可开始影子运行")
        if row.history_status != "passed":
            raise ServiceException(
                "历史验证未通过，不能开始影子运行",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "history_validation_required"},
            )
        row.stage = "SHADOW"
        row.shadow_run_id = uuid.uuid4().hex
        row.shadow_started_at = datetime.now(tz=timezone.utc)
        self._session.flush()
        self._audit_and_emit(row, action="lab_start", user_id=user_id)
        self._session.commit()
        return row

    def promote(
        self, *, candidate_id: int, user_id: int, trading_mode: str, canary_scope: dict | None = None,
    ) -> LabCandidate:
        row = self._get_checked(candidate_id, trading_mode)
        if row.stage == "SHADOW":
            self._assert_canary_scope(canary_scope, trading_mode)
            self._assert_promote_gate(row)
            self._retire_current_slot_candidate(trading_mode, "CANARY", exclude_id=row.id)
            thresholds = get_thresholds(self._session, trading_mode)
            version = self._versions.apply(
                trading_mode=trading_mode, slot="canary",
                params=merge_params(self._versions.live_params(trading_mode), row.params_json),
                candidate_id=row.id, change_type="lab_canary",
                trigger_source="manual_promote", approved_by=str(user_id),
                reason="promote_canary", canary_scope=canary_scope,
                canary_size_scale_cap=float(thresholds["canary_size_scale_cap"]),
            )
            row.stage = "CANARY"
            row.canary_scope_json = canary_scope
            row.canary_started_at = datetime.now(tz=timezone.utc)
            row.applied_version_id = version.id
            row.evidence_json = {"shadow": self.compare_metrics(row)}
        elif row.stage == "CANARY":
            reason = self._live_gate_reason(row)
            if reason:
                raise ServiceException(
                    f"promote 门槛未达标: {reason}",
                    error_code=ErrorCode.VALIDATION_ERROR,
                    details={"reason_code": "promote_gate_failed"},
                )
            self._retire_current_slot_candidate(trading_mode, "LIVE", exclude_id=row.id)
            version = self._versions.apply(
                trading_mode=trading_mode, slot="live",
                params=merge_params(self._versions.live_params(trading_mode), row.params_json),
                candidate_id=row.id, change_type="lab_live",
                trigger_source="manual_promote", approved_by=str(user_id),
                reason="promote_live",
            )
            # 上线后结束对应灰度槽
            if self._versions.current_canary(trading_mode) is not None:
                canary = self._versions.current_canary(trading_mode)
                if canary is not None:
                    canary.rolled_back_at = datetime.now(tz=timezone.utc)
                from src.services.lab.evolution_config import upsert_state
                upsert_state(self._session, trading_mode, "current_canary_version_id", None)
            row.stage = "LIVE"
            row.applied_version_id = version.id
            row.evidence_json = {**(row.evidence_json or {}), "canary": self._canary_evidence(row)}
        else:
            raise ServiceException(f"候选 stage={row.stage}, 不可 promote")
        row.promoted_by = user_id
        row.promoted_at = datetime.now(tz=timezone.utc)
        self._session.flush()
        self._audit_and_emit(row, action="lab_promote", user_id=user_id)
        self._audit_version(row, action="lab_version_apply", user_id=user_id)
        self._session.commit()
        return row

    def terminate(self, *, candidate_id: int, user_id: int, trading_mode: str, reason: str = "") -> LabCandidate:
        row = self._get_checked(candidate_id, trading_mode)
        if row.stage in ("RETIRED", "ROLLED_BACK"):
            raise ServiceException(f"候选已归档 (stage={row.stage})")
        if self._is_applied(row, trading_mode):
            raise ServiceException(
                "当前生效候选不能直接终止，请先回滚版本",
                error_code=ErrorCode.CONFLICT,
                details={"reason_code": "candidate_in_use"},
            )
        row.stage = "RETIRED"
        row.terminated_at = datetime.now(tz=timezone.utc)
        row.rollback_reason = reason or None
        self._session.flush()
        self._audit_and_emit(row, action="lab_retire", user_id=user_id, reason=reason)
        self._session.commit()
        return row

    def rollback(self, *, candidate_id: int, reason: str, trading_mode: str) -> LabCandidate:
        """兼容旧调度入口: 仅 CANARY 候选。真正恢复参数走 rollback_version。"""
        row = self._get_checked(candidate_id, trading_mode)
        if row.stage != "CANARY":
            raise ServiceException(f"候选 stage={row.stage}, 仅 CANARY 可回滚")
        self.rollback_version(
            trading_mode=trading_mode, slot="canary", target_version_id=None,
            reason=reason, user_id=0, trigger_source="auto_rollback",
        )
        self._session.refresh(row)
        return row

    def rollback_version(
        self, *, trading_mode: str, slot: str | None, target_version_id: int | None,
        reason: str, user_id: int, trigger_source: str = "manual_rollback",
    ) -> dict:
        if slot not in {"live", "canary"}:
            raise ServiceException(
                "回滚必须指定 slot=live 或 slot=canary",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "rollback_slot_required"},
            )
        restored = self._versions.rollback_slot(
            trading_mode=trading_mode, slot=slot, target_version_id=target_version_id,
            trigger_source=trigger_source, approved_by="system" if user_id == 0 else str(user_id),
            reason=reason,
        )
        stage = "CANARY" if slot == "canary" else "LIVE"
        current = list(
            self._session.execute(
                select(LabCandidate)
                .where(LabCandidate.trading_mode == trading_mode)
                .where(LabCandidate.stage == stage)
            )
            .scalars()
        )
        for cand in current:
            cand.stage = "ROLLED_BACK"
            cand.terminated_at = datetime.now(tz=timezone.utc)
            cand.rollback_reason = reason
            self._audit_and_emit(cand, action="lab_rollback", user_id=user_id, reason=reason)
        self._session.add(AuditLog(
            account_id=1, user_id=user_id, action="lab_version_rollback",
            resource_type="parameter_version", resource_id=str(restored.id) if restored else slot,
            after_json={"slot": slot, "reason": reason, "trading_mode": trading_mode, "target_version_id": target_version_id},
        ))
        self._session.flush()
        self._session.commit()
        return self._versions.active_payload(trading_mode=trading_mode)

    def list_candidates(
        self, *, trading_mode: str, stage: str | None = None, source: str | None = None,
        history_status: str | None = None,
    ) -> list[dict]:
        rows = lab_candidate_crud.find_all(self._session, trading_mode=trading_mode)
        out = []
        for row in rows:
            if stage and row.stage != stage:
                continue
            if source and row.source != source:
                continue
            if history_status and row.history_status != history_status:
                continue
            out.append(self.candidate_detail(row))
        return out

    def candidate_detail(self, row: LabCandidate) -> dict:
        progress = self.shadow_progress(row)
        blocked = self._promote_gate_reason(row)
        return {
            "id": row.id,
            "name": row.name,
            "description": row.description,
            "source": row.source,
            "stage": row.stage,
            "params": row.params_json,
            "shadow_progress": progress,
            "shadow_days_target": row.shadow_days_target,
            "shadow_started_at": row.shadow_started_at.isoformat() if row.shadow_started_at else None,
            "promote_eligible": blocked is None,
            "promote_blocked_reason": blocked,
            "metrics": self.compare_metrics(row),
            "rollback_reason": row.rollback_reason,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "history_status": row.history_status,
            "history_result": row.history_result,
            "history_checked_at": row.history_checked_at.isoformat() if row.history_checked_at else None,
            "base_version_id": row.base_version_id,
            "applied_version_id": row.applied_version_id,
            "evidence_json": row.evidence_json,
            "param_changes": row.param_changes_json or [],
            "sample_scope": row.sample_scope_json,
            "sample_count": row.sample_count,
            "generated_at": row.generated_at.isoformat() if row.generated_at else None,
            "agent_version_id": row.agent_version_id,
        }

    def shadow_progress(self, row: LabCandidate) -> float:
        if row.shadow_started_at is None:
            return 0.0
        started = row.shadow_started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        elapsed_days = (datetime.now(tz=timezone.utc) - started).total_seconds() / 86400
        return min(1.0, elapsed_days / max(row.shadow_days_target, 1))

    def compare_metrics(self, row: LabCandidate) -> dict:
        shadow = {"decisions": 0, "simulated_pnl_pct": 0.0, "win_rate": None}
        groups: dict[str, dict] = {}
        if row.shadow_run_id:
            decisions = list(
                self._session.execute(
                    select(ShadowDecision)
                    .where(ShadowDecision.shadow_run_id == row.shadow_run_id)
                )
                .scalars()
            )
            shadow["decisions"] = len(decisions)
            decision_ids = [d.id for d in decisions]
            evals = []
            if decision_ids:
                evals = list(
                    self._session.execute(
                        select(ShadowEvaluation)
                        .where(ShadowEvaluation.shadow_decision_id.in_(decision_ids))
                    )
                    .scalars()
                )
            eval_by_id = {e.shadow_decision_id: e for e in evals}
            pnls = []
            for sd in decisions:
                proposal = sd.proposal_json or {}
                key = f"{proposal.get('asset_class') or 'UNKNOWN'}|{proposal.get('market_type') or 'SPOT'}|{proposal.get('position_side') or _side_from_action(proposal.get('action'))}"
                bucket = groups.setdefault(key, {
                    "asset_class": proposal.get("asset_class") or "UNKNOWN",
                    "market_type": proposal.get("market_type") or "SPOT",
                    "position_side": proposal.get("position_side") or _side_from_action(proposal.get("action")),
                    "decisions": 0, "simulated_pnl_pct": 0.0,
                })
                bucket["decisions"] += 1
                ev = eval_by_id.get(sd.id)
                if ev is not None and ev.shadow_pnl_sim is not None:
                    pnl = float(ev.shadow_pnl_sim)
                    pnls.append(pnl)
                    bucket["simulated_pnl_pct"] += pnl
            if pnls:
                shadow["simulated_pnl_pct"] = sum(pnls)
                shadow["win_rate"] = sum(1 for p in pnls if p > 0) / len(pnls)

        live = {"trades": 0, "net_pnl_pct": 0.0, "win_rate": None}
        live_groups: dict[str, dict] = {}
        if row.shadow_started_at is not None:
            trades = list(
                self._session.execute(
                    select(Trade)
                    .where(Trade.trading_mode == row.trading_mode)
                    .where(Trade.closed_at >= row.shadow_started_at)
                )
                .scalars()
            )
            live["trades"] = len(trades)
            if trades:
                pnls = [float(t.pnl_pct or 0) for t in trades]
                live["net_pnl_pct"] = sum(pnls)
                live["win_rate"] = sum(1 for p in pnls if p > 0) / len(pnls)
            for t in trades:
                key = f"{t.asset_class or 'UNKNOWN'}|{t.market_type or 'SPOT'}|{t.position_side or t.side or 'LONG'}"
                bucket = live_groups.setdefault(key, {
                    "asset_class": t.asset_class or "UNKNOWN",
                    "market_type": t.market_type or "SPOT",
                    "position_side": t.position_side or t.side or "LONG",
                    "trades": 0, "net_pnl_pct": 0.0,
                })
                bucket["trades"] += 1
                bucket["net_pnl_pct"] += float(t.pnl_pct or 0)
        grouped = []
        for key, shadow_bucket in groups.items():
            live_bucket = live_groups.get(key, {"trades": 0, "net_pnl_pct": 0.0})
            grouped.append({**shadow_bucket, "live_trades": live_bucket.get("trades", 0), "live_net_pnl_pct": live_bucket.get("net_pnl_pct", 0.0)})
        return {
            "shadow": shadow,
            "live": live,
            "groups": grouped,
            "summary": {"shadow": shadow, "live": live},
        }

    def history(self, *, trading_mode: str, limit: int = 50) -> list[dict]:
        rows = list(
            self._session.execute(
                select(AuditLog)
                .where(AuditLog.resource_type.in_(["lab_candidate", "parameter_version", "evolution"]))
                .order_by(AuditLog.id.desc())
                .limit(limit)
            )
            .scalars()
        )
        items = []
        for r in rows:
            action = r.action.removeprefix("lab_") if r.action.startswith("lab_") else r.action
            items.append({
                "action": action,
                "candidate_id": int(r.resource_id) if r.resource_type == "lab_candidate" and r.resource_id and str(r.resource_id).isdigit() else None,
                "candidate_name": (r.after_json or {}).get("name"),
                "stage": (r.after_json or {}).get("stage"),
                "reason": (r.after_json or {}).get("reason"),
                "operator": "system" if r.user_id == 0 else str(r.user_id),
                "at": r.created_at.isoformat() if r.created_at else None,
            })
        return items

    def _assert_canary_scope(self, canary_scope: dict | None, trading_mode: str) -> None:
        symbols = (canary_scope or {}).get("symbols") if isinstance(canary_scope, dict) else None
        if not symbols:
            raise ServiceException(
                "晋级灰度必须提供非空 canary_scope.symbols",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "canary_scope_required"},
            )
        enabled = list(
            self._session.execute(
                select(SymbolConfig)
                .where(SymbolConfig.enabled.is_(True))
            )
            .scalars()
        )
        if enabled:
            allowed = {s.symbol for s in enabled}
            unknown = [s for s in symbols if s not in allowed]
            if unknown:
                raise ServiceException(
                    f"canary_scope 含范围外标的: {unknown}",
                    error_code=ErrorCode.VALIDATION_ERROR,
                    details={"reason_code": "canary_scope_required", "unknown_symbols": unknown},
                )

    def _assert_promote_gate(self, row: LabCandidate) -> None:
        reason = self._promote_gate_reason(row)
        if reason:
            raise ServiceException(
                f"promote 门槛未达标: {reason}",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "promote_gate_failed"},
            )

    def _promote_gate_reason(self, row: LabCandidate) -> str | None:
        if row.stage == "QUEUED":
            if row.history_status != "passed":
                return f"history_status={row.history_status}"
            return "尚未开始影子运行"
        if row.stage == "SHADOW":
            thresholds = get_thresholds(self._session, row.trading_mode)
            progress = self.shadow_progress(row)
            min_progress = float(thresholds["shadow_min_progress"])
            if progress < min_progress:
                return f"影子期进度 {progress:.0%} < {min_progress:.0%}"
            metrics = self.compare_metrics(row)
            min_decisions = int(thresholds["shadow_min_decisions"])
            if metrics["shadow"]["decisions"] < min_decisions:
                return f"影子样本 {metrics['shadow']['decisions']} < {min_decisions}"
            if metrics["shadow"]["simulated_pnl_pct"] <= metrics["live"]["net_pnl_pct"]:
                return "影子模拟收益未优于线上基线"
            return None
        if row.stage == "CANARY":
            return self._live_gate_reason(row)
        if row.stage == "LIVE":
            return "已上线"
        return f"stage={row.stage} 不可申请晋级"

    def _live_gate_reason(self, row: LabCandidate) -> str | None:
        thresholds = get_thresholds(self._session, row.trading_mode)
        started = row.canary_started_at or row.promoted_at
        if started is None:
            return "灰度尚未开始"
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(tz=timezone.utc) - started).total_seconds() / 86400
        min_days = float(thresholds["canary_min_days"])
        if elapsed < min_days:
            return f"灰度持续 {elapsed:.1f} 日 < {min_days:.0f} 日"
        evidence = self._canary_evidence(row)
        min_trades = int(thresholds["canary_min_trades"])
        if evidence["trades"] < min_trades:
            return f"灰度归因平仓 {evidence['trades']} < {min_trades}"
        if evidence["version_net"] < evidence["baseline_net"]:
            return "灰度版本净值低于基线"
        if row.rollback_reason:
            return "灰度期间已触发回滚"
        return None

    def _canary_evidence(self, row: LabCandidate) -> dict:
        started = row.canary_started_at or row.promoted_at
        trades = []
        if started is not None:
            trades = list(
                self._session.execute(
                    select(Trade)
                    .where(Trade.trading_mode == row.trading_mode)
                    .where(Trade.closed_at >= started)
                    .where(Trade.parameter_version_id == row.applied_version_id)
                )
                .scalars()
            )
        version_net = sum(float(t.pnl_pct or 0) for t in trades)
        baseline_stmt = (
            select(Trade)
            .where(Trade.trading_mode == row.trading_mode)
            .order_by(Trade.closed_at.desc())
            .limit(max(len(trades), 10))
        )
        if started is not None:
            baseline_stmt = (
                select(Trade)
                .where(Trade.trading_mode == row.trading_mode)
                .where(Trade.closed_at < started)
                .order_by(Trade.closed_at.desc())
                .limit(max(len(trades), 10))
            )
        baseline = list(self._session.execute(baseline_stmt).scalars())
        baseline_net = sum(float(t.pnl_pct or 0) for t in baseline)
        return {"trades": len(trades), "version_net": version_net, "baseline_net": baseline_net}

    def _retire_current_slot_candidate(self, trading_mode: str, stage: str, exclude_id: int) -> None:
        rows = list(
            self._session.execute(
                select(LabCandidate)
                .where(LabCandidate.trading_mode == trading_mode)
                .where(LabCandidate.stage == stage)
            )
            .scalars()
        )
        for row in rows:
            if row.id == exclude_id:
                continue
            row.stage = "RETIRED"
            row.terminated_at = datetime.now(tz=timezone.utc)
            row.rollback_reason = "superseded"
            self._audit_and_emit(row, action="lab_retire", user_id=0, reason="superseded")

    def _is_applied(self, row: LabCandidate, trading_mode: str) -> bool:
        live_id, canary_id = self._versions.current_ids(trading_mode)
        return row.applied_version_id in {live_id, canary_id} and row.stage in {"CANARY", "LIVE"}

    def _get_checked(self, candidate_id: int, trading_mode: str) -> LabCandidate:
        row = lab_candidate_crud.get(self._session, candidate_id)
        if row.trading_mode != trading_mode:
            raise ServiceException("候选不属于当前 trading_mode")
        return row

    def _audit_and_emit(
        self, row: LabCandidate, *, action: str, user_id: int, reason: str = "",
    ) -> None:
        self._session.add(AuditLog(
            account_id=1, user_id=user_id, action=action,
            resource_type="lab_candidate", resource_id=str(row.id),
            after_json={"name": row.name, "stage": row.stage, "reason": reason or None},
        ))
        self._session.flush()
        if self._outbox is not None:
            self._outbox.record(
                self._session,
                aggregate_type="lab_candidate", aggregate_id=row.id,
                event=LabUpdate(candidate_id=row.id, stage=row.stage, reason=reason or None),
                account_id=1, trading_mode=row.trading_mode,
                trace_id=f"lab:{row.id}:{action}",
            )

    def _audit_version(self, row: LabCandidate, *, action: str, user_id: int) -> None:
        self._session.add(AuditLog(
            account_id=1, user_id=user_id, action=action,
            resource_type="parameter_version", resource_id=str(row.applied_version_id or ""),
            after_json={"candidate_id": row.id, "stage": row.stage, "version_id": row.applied_version_id},
        ))
        self._session.flush()


def _side_from_action(action: str | None) -> str:
    if action in {"OPEN_SHORT", "CLOSE_SHORT"}:
        return "SHORT"
    return "LONG"
