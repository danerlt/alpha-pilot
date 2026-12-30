"""parameter_versions apply / query / rollback, isolated by trading_mode and slot."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.models.account_entity import ParameterVersion
from src.services.lab.evolution_config import get_state_row, get_thresholds, upsert_state
from src.services.lab.whitelist import DEFAULT_PARAMS, merge_params, param_changes


class ParameterVersionService:
    def __init__(self, session: Session):
        self._session = session

    def list_versions(self, *, trading_mode: str, limit: int = 50) -> list[dict]:
        rows = list(
            self._session.execute(
                select(ParameterVersion)
                .where(ParameterVersion.trading_mode == trading_mode)
                .order_by(ParameterVersion.id.desc())
                .limit(limit)
            )
            .scalars()
        )
        live_id, canary_id = self.current_ids(trading_mode)
        return [self.to_read(row, live_id=live_id, canary_id=canary_id) for row in rows]

    def active_payload(self, *, trading_mode: str) -> dict:
        live_id, canary_id = self.current_ids(trading_mode)
        live = self._session.get(ParameterVersion, live_id) if live_id else None
        canary = self._session.get(ParameterVersion, canary_id) if canary_id else None
        if live is not None and live.trading_mode != trading_mode:
            live = None
        if canary is not None and canary.trading_mode != trading_mode:
            canary = None
        return {
            "trading_mode": trading_mode,
            "live": self.to_read(live, live_id=live_id, canary_id=canary_id) if live else None,
            "canary": self.to_read(canary, live_id=live_id, canary_id=canary_id) if canary else None,
        }

    def current_ids(self, trading_mode: str) -> tuple[int | None, int | None]:
        live_row = get_state_row(self._session, trading_mode, "current_live_version_id")
        canary_row = get_state_row(self._session, trading_mode, "current_canary_version_id")
        live_id = int(live_row.value_json) if live_row is not None and live_row.value_json not in (None, "") else None
        canary_id = int(canary_row.value_json) if canary_row is not None and canary_row.value_json not in (None, "") else None
        return live_id, canary_id

    def current_live(self, trading_mode: str) -> ParameterVersion | None:
        live_id, _ = self.current_ids(trading_mode)
        if live_id is None:
            return None
        row = self._session.get(ParameterVersion, live_id)
        if row is None or row.trading_mode != trading_mode or row.slot != "live":
            return None
        return row

    def current_canary(self, trading_mode: str) -> ParameterVersion | None:
        _, canary_id = self.current_ids(trading_mode)
        if canary_id is None:
            return None
        row = self._session.get(ParameterVersion, canary_id)
        if row is None or row.trading_mode != trading_mode or row.slot != "canary":
            return None
        return row

    def live_params(self, trading_mode: str) -> dict:
        row = self.current_live(trading_mode)
        if row is None:
            return dict(DEFAULT_PARAMS)
        payload = row.new_value_json or {}
        return merge_params(payload.get("params") or payload, None)

    def apply(
        self, *, trading_mode: str, slot: str, params: dict, candidate_id: int | None,
        change_type: str, trigger_source: str, approved_by: str, reason: str,
        canary_scope: dict | None = None, canary_size_scale_cap: float | None = None,
        previous_override: int | None = None,
    ) -> ParameterVersion:
        if slot not in {"live", "canary"}:
            raise ServiceException("slot 只能是 live 或 canary", error_code=ErrorCode.VALIDATION_ERROR)
        live_id, canary_id = self.current_ids(trading_mode)
        previous_id = previous_override if previous_override is not None else (live_id if slot == "live" else canary_id)
        old_params = self.live_params(trading_mode) if slot == "live" else (
            merge_params((self.current_canary(trading_mode).new_value_json or {}).get("params"), None)
            if self.current_canary(trading_mode) else self.live_params(trading_mode)
        )
        new_value = {
            "params": merge_params(params, None),
            "candidate_id": candidate_id,
            "stage": "LIVE" if slot == "live" else "CANARY",
        }
        if slot == "canary":
            new_value["canary"] = {
                "scope": canary_scope or {},
                "size_scale_cap": canary_size_scale_cap,
            }
        row = ParameterVersion(
            account_id=1,
            change_type=change_type,
            old_value_json={"params": old_params},
            new_value_json=new_value,
            reason=reason,
            applied_at=datetime.now(tz=timezone.utc),
            trading_mode=trading_mode,
            slot=slot,
            previous_version_id=previous_id,
            trigger_source=trigger_source,
            approved_by=approved_by,
            canary_scope_json=canary_scope if slot == "canary" else None,
        )
        self._session.add(row)
        self._session.flush()
        if previous_id:
            prev = self._session.get(ParameterVersion, previous_id)
            if prev is not None and prev.trading_mode == trading_mode and prev.slot == slot:
                prev.rolled_back_at = datetime.now(tz=timezone.utc)
        upsert_state(
            self._session, trading_mode,
            "current_live_version_id" if slot == "live" else "current_canary_version_id",
            row.id,
        )
        return row

    def rollback_slot(
        self, *, trading_mode: str, slot: str, target_version_id: int | None,
        trigger_source: str, approved_by: str, reason: str,
    ) -> ParameterVersion | None:
        live_id, canary_id = self.current_ids(trading_mode)
        current_id = live_id if slot == "live" else canary_id
        if current_id is None:
            raise ServiceException(
                f"当前没有 {slot} 版本可回滚",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "rollback_slot_empty"},
            )
        current = self._session.get(ParameterVersion, current_id)
        if current is None or current.trading_mode != trading_mode or current.slot != slot:
            raise ServiceException("当前槽版本不属于该 trading_mode", error_code=ErrorCode.VALIDATION_ERROR)

        target: ParameterVersion | None = None
        if target_version_id is not None:
            target = self._session.get(ParameterVersion, target_version_id)
            if target is None or target.trading_mode != trading_mode or target.slot != slot:
                raise ServiceException(
                    "target_version_id 必须属于当前 trading_mode 和请求 slot",
                    error_code=ErrorCode.VALIDATION_ERROR,
                    details={"reason_code": "rollback_target_mismatch"},
                )
        else:
            if current.previous_version_id:
                target = self._session.get(ParameterVersion, current.previous_version_id)
                if target is not None and (target.trading_mode != trading_mode or target.slot != slot):
                    target = None

        current.rolled_back_at = datetime.now(tz=timezone.utc)
        if target is None:
            upsert_state(
                self._session, trading_mode,
                "current_live_version_id" if slot == "live" else "current_canary_version_id",
                None,
            )
            if slot == "live":
                thresholds = get_thresholds(self._session, trading_mode)
                upsert_state(
                    self._session, trading_mode, "degrade_size_scale_mult",
                    float(thresholds["degrade_size_scale_mult"]),
                )
            return None

        restored = self.apply(
            trading_mode=trading_mode, slot=slot,
            params=(target.new_value_json or {}).get("params") or {},
            candidate_id=(target.new_value_json or {}).get("candidate_id"),
            change_type="lab_rollback", trigger_source=trigger_source,
            approved_by=approved_by, reason=reason,
            canary_scope=target.canary_scope_json if slot == "canary" else None,
            canary_size_scale_cap=((target.new_value_json or {}).get("canary") or {}).get("size_scale_cap"),
            previous_override=target.id,
        )
        return restored

    def to_read(self, row: ParameterVersion, *, live_id: int | None, canary_id: int | None) -> dict:
        payload = row.new_value_json or {}
        old_params = (row.old_value_json or {}).get("params") or {}
        new_params = payload.get("params") or {}
        return {
            "version_id": row.id,
            "trading_mode": row.trading_mode,
            "slot": row.slot,
            "change_type": row.change_type,
            "changes": param_changes(old_params, new_params),
            "previous_version_id": row.previous_version_id,
            "applied_at": row.applied_at.isoformat() if row.applied_at else None,
            "rolled_back_at": row.rolled_back_at.isoformat() if row.rolled_back_at else None,
            "trigger_source": row.trigger_source,
            "approved_by": row.approved_by,
            "candidate_id": payload.get("candidate_id"),
            "canary_scope": row.canary_scope_json if row.slot == "canary" else None,
            "is_current_live": live_id == row.id,
            "is_current_canary": canary_id == row.id,
        }
