"""首次启动向导：只读自检与人工确认。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from src.common.exception.errors import BusinessRuleException, ServiceException
from src.common.numeric import validate_finite_number
from src.common.response.response_code import ErrorCode
from src.configs.app_configs import get_settings
from src.core.exchange.adapter import ExchangeAdapter
from src.models.audit_log import AuditLog
from src.models.onboarding_state import OnboardingState
from src.models.risk_event import RiskEvent
from src.models.symbol_config import SymbolConfig
from src.services.execution.reconciliation import ReconciliationService
from src.services.risk.hard_limits import read_limits
from src.services.risk.kill_switch import KillSwitchService
from src.utils.log import get_logger

logger = get_logger(__name__)

CHECK_TIMEOUT_HINT = 5
ALLOWED_SYMBOLS = {("BTCUSDT", "SPOT"), ("BTCUSDT", "USDM_PERP"), ("ETHUSDT", "SPOT"), ("ETHUSDT", "USDM_PERP")}
HARD_BOUNDS = {
    "max_position_size_pct": (0.01, 0.20),
    "max_daily_loss_pct": (0.001, 0.03),
    "max_consecutive_losses": (1, 3),
    "max_single_risk_pct": (0.001, 0.01),
    "max_leverage_crypto": (1, 5),
    "max_leverage_stock_token": (1, 3),
    "max_futures_isolated_unrealized_loss_pct": (0.05, 0.50),
    "max_spot_unrealized_loss_pct": (0.02, 0.15),
    "max_total_unrealized_loss_pct": (0.005, 0.05),
    "max_total_equity_drawdown_pct": (0.01, 0.10),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


class OnboardingService:
    def __init__(self, session: Session, adapter: ExchangeAdapter):
        self._session = session
        self._adapter = adapter

    def get_or_create(self, *, account_id: int, trading_mode: str) -> OnboardingState:
        row = (
            self._session.query(OnboardingState)
            .filter(OnboardingState.account_id == account_id)
            .filter(OnboardingState.trading_mode == trading_mode)
            .first()
        )
        if row is None:
            row = OnboardingState(account_id=account_id, trading_mode=trading_mode, status="NOT_STARTED")
            self._session.add(row)
            self._session.flush()
        return row

    def summary(self, *, account_id: int, trading_mode: str) -> dict:
        row = self.get_or_create(account_id=account_id, trading_mode=trading_mode)
        return {
            "trading_mode": trading_mode,
            "status": row.status,
            "completed": row.status == "COMPLETED",
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            "last_check_passed": bool(row.last_check_passed),
        }

    def status_out(self, *, account_id: int, trading_mode: str) -> dict:
        row = self.get_or_create(account_id=account_id, trading_mode=trading_mode)
        checks = (row.last_check_snapshot_json or {}).get("checks") or []
        return {
            "id": row.id,
            "account_id": row.account_id,
            "trading_mode": row.trading_mode,
            "status": row.status,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            "completed_by_user_id": row.completed_by_user_id,
            "last_verified_at": row.last_verified_at.isoformat() if row.last_verified_at else None,
            "last_verified_by_user_id": row.last_verified_by_user_id,
            "last_check_passed": bool(row.last_check_passed),
            "last_check_snapshot_json": row.last_check_snapshot_json,
            "checklist_ack_json": row.checklist_ack_json,
            "checks": checks,
            "can_complete": all(c.get("level") != "BLOCKING" for c in checks) if checks else False,
        }

    def self_check(self, *, account_id: int, trading_mode: str) -> dict:
        if self._adapter.trading_mode != trading_mode:
            raise ServiceException("adapter trading_mode mismatch", ErrorCode.CONFLICT)
        row = self.get_or_create(account_id=account_id, trading_mode=trading_mode)
        if row.status == "NOT_STARTED":
            row.status = "IN_PROGRESS"
        checks = [
            self._check_trading_mode(trading_mode),
            self._check_connectivity(trading_mode),
            self._check_filters(),
            self._check_hard_limits(),
            self._check_reconciliation(account_id, trading_mode),
            self._check_kill_switch(account_id, trading_mode),
        ]
        passed = all(c["level"] != "BLOCKING" for c in checks)
        row.last_check_passed = passed
        row.last_check_snapshot_json = {"checks": checks, "checked_at": _now().isoformat()}
        self._session.flush()
        return self.status_out(account_id=account_id, trading_mode=trading_mode)

    def complete(
        self,
        *,
        account_id: int,
        trading_mode: str,
        confirmation: str,
        checklist_ack: dict,
        ack_mainnet_real_funds: bool | None,
        enabled_symbols: list[dict] | None,
        operator_user_id: int,
        reason: str | None = None,
    ) -> dict:
        expected = "CONFIRM ONBOARDING MAINNET" if trading_mode == "mainnet" else "CONFIRM ONBOARDING TESTNET"
        required_flags = [
            "ack_trading_mode_verified",
            "ack_hard_limits_reviewed",
            "ack_stop_loss_boundary_understood",
            "ack_manual_recovery_required",
        ]
        if confirmation != expected or any(checklist_ack.get(k) is not True for k in required_flags):
            raise BusinessRuleException("首次启动确认缺少显式确认口令", ErrorCode.ONBOARDING_CONFIRM_REQUIRED)
        if trading_mode == "mainnet" and ack_mainnet_real_funds is not True:
            raise BusinessRuleException("首次启动确认缺少显式确认口令", ErrorCode.ONBOARDING_CONFIRM_REQUIRED)

        row = self.get_or_create(account_id=account_id, trading_mode=trading_mode)
        snap = row.last_check_snapshot_json or {}
        checked_at = snap.get("checked_at")
        stale = True
        if checked_at:
            try:
                ts = datetime.fromisoformat(checked_at)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                stale = (_now() - ts) > timedelta(seconds=60)
            except ValueError:
                stale = True
        if stale or not snap.get("checks"):
            self.self_check(account_id=account_id, trading_mode=trading_mode)
            row = self.get_or_create(account_id=account_id, trading_mode=trading_mode)
        checks = (row.last_check_snapshot_json or {}).get("checks") or []
        if any(c.get("level") == "BLOCKING" for c in checks) or not row.last_check_passed:
            raise BusinessRuleException("自检存在 BLOCKING 项，禁止完成向导", ErrorCode.RISK_REJECTED)

        if enabled_symbols:
            self._apply_symbol_scope(enabled_symbols, account_id=account_id, operator_user_id=operator_user_id, trading_mode=trading_mode)

        before = {"status": row.status, "trading_mode": trading_mode}
        now = _now()
        first = row.status != "COMPLETED"
        if first:
            row.status = "COMPLETED"
            row.completed_at = now
            row.completed_by_user_id = operator_user_id
        row.last_verified_at = now
        row.last_verified_by_user_id = operator_user_id
        row.checklist_ack_json = {**checklist_ack, "confirmation": confirmation, "ack_mainnet_real_funds": ack_mainnet_real_funds}
        self._session.add(AuditLog(
            account_id=account_id, user_id=operator_user_id,
            action="onboarding_completed" if first else "onboarding_reverified",
            resource_type="onboarding", resource_id=f"{account_id}:{trading_mode}",
            before_json=before,
            after_json={
                "trading_mode": trading_mode, "status": row.status,
                "checklist_ack_json": row.checklist_ack_json,
                "check_levels": [c.get("level") for c in checks],
                "operator_user_id": operator_user_id, "reason": reason,
            },
        ))
        self._session.flush()
        return self.status_out(account_id=account_id, trading_mode=trading_mode)

    def _apply_symbol_scope(self, enabled_symbols: list[dict], *, account_id: int, operator_user_id: int, trading_mode: str) -> None:
        limits = read_limits(self._session)
        global_cap = float(limits["max_position_size_pct"])
        before = []
        after = []
        for item in enabled_symbols:
            symbol = str(item.get("symbol") or "")
            market_type = str(item.get("market_type") or "")
            if (symbol, market_type) not in ALLOWED_SYMBOLS:
                raise BusinessRuleException("标的不在白名单", ErrorCode.VALIDATION_ERROR)
            cfg = (
                self._session.query(SymbolConfig)
                .filter(SymbolConfig.symbol == symbol)
                .filter(SymbolConfig.market_type == market_type)
                .first()
            )
            if cfg is None:
                raise BusinessRuleException("标的配置不存在", ErrorCode.NOT_FOUND)
            before.append({"symbol": symbol, "market_type": market_type, "enabled": cfg.enabled, "max_position_size_pct": float(cfg.max_position_size_pct) if cfg.max_position_size_pct is not None else None})
            if "enabled" in item:
                if not isinstance(item["enabled"], bool):
                    raise ServiceException("enabled 不能为布尔值以外类型", ErrorCode.VALIDATION_ERROR)
                cfg.enabled = bool(item["enabled"])
            if item.get("max_position_size_pct") is not None:
                pct = validate_finite_number(item["max_position_size_pct"], field="max_position_size_pct", min_val=0.01, max_val=global_cap)
                cfg.max_position_size_pct = pct
            after.append({"symbol": symbol, "market_type": market_type, "enabled": cfg.enabled, "max_position_size_pct": float(cfg.max_position_size_pct) if cfg.max_position_size_pct is not None else None})
        self._session.add(AuditLog(
            account_id=account_id, user_id=operator_user_id, action="onboarding_symbol_scope_updated",
            resource_type="onboarding", resource_id=f"{account_id}:{trading_mode}",
            before_json={"symbols": before}, after_json={"symbols": after},
        ))
        self._session.flush()

    def _item(self, key: str, level: str, reason: str) -> dict:
        return {"check_key": key, "level": level, "reason": reason}

    def _check_trading_mode(self, trading_mode: str) -> dict:
        settings = get_settings()
        mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else str(settings.TRADING_MODE)
        if mode not in {"testnet", "mainnet"} or trading_mode not in {"testnet", "mainnet"}:
            return self._item("trading_mode_safety", "BLOCKING", f"非法 trading_mode={mode}")
        if trading_mode == "mainnet":
            return self._item("trading_mode_safety", "WARNING", "当前为主网，须二次风险确认")
        return self._item("trading_mode_safety", "PASS", "testnet")

    def _check_connectivity(self, trading_mode: str) -> dict:
        try:
            ticker = self._adapter.get_ticker("BTCUSDT", market_type="SPOT")
            perm = self._adapter.get_account_permissions(raise_on_error=True) or {}
        except Exception as exc:
            return self._item("exchange_connectivity", "BLOCKING", f"connectivity_error:{str(exc)[:120]}")
        if float(ticker.price) <= 0:
            return self._item("exchange_connectivity", "BLOCKING", "ticker price invalid")
        if not perm.get("read") or not perm.get("trade"):
            return self._item("exchange_connectivity", "BLOCKING", "API 权限不足")
        if trading_mode == "mainnet" and perm.get("withdraw"):
            return self._item("exchange_connectivity", "BLOCKING", "主网检测到 withdraw=True")
        enabled_fut = (
            self._session.query(SymbolConfig)
            .filter(SymbolConfig.enabled.is_(True))
            .filter(SymbolConfig.market_type == "USDM_PERP")
            .filter(SymbolConfig.symbol.in_(["BTCUSDT", "ETHUSDT"]))
            .count()
        )
        if enabled_fut and not perm.get("futures"):
            return self._item("exchange_connectivity", "BLOCKING", "已启用合约标的但 futures=False")
        if trading_mode == "testnet" and perm.get("withdraw") is False:
            return self._item("exchange_connectivity", "WARNING", "testnet withdraw 不可探测")
        return self._item("exchange_connectivity", "PASS", "connected")

    def _check_filters(self) -> dict:
        rows = (
            self._session.query(SymbolConfig)
            .filter(SymbolConfig.enabled.is_(True))
            .filter(SymbolConfig.symbol.in_(["BTCUSDT", "ETHUSDT"]))
            .all()
        )
        if not rows:
            return self._item("exchange_filters_ready", "BLOCKING", "已启用标的数为 0")
        stale = False
        now = _now()
        for cfg in rows:
            tick = float(cfg.tick_size or 0)
            step = float(cfg.step_size or 0)
            min_qty = float(cfg.min_qty or 0)
            if tick <= 0 or step <= 0 or min_qty <= 0:
                remote = self._adapter.get_exchange_filters(cfg.symbol, market_type=cfg.market_type)
                if remote is None or remote.tick_size <= 0 or remote.step_size <= 0 or remote.min_qty <= 0:
                    return self._item("exchange_filters_ready", "BLOCKING", f"{cfg.symbol}:{cfg.market_type} 过滤器无效")
            synced = cfg.filters_synced_at
            if synced is None or (now - (synced if synced.tzinfo else synced.replace(tzinfo=timezone.utc))).total_seconds() > 86400:
                stale = True
        if stale:
            return self._item("exchange_filters_ready", "WARNING", "过滤器超过 24h 未同步")
        return self._item("exchange_filters_ready", "PASS", "filters ready")

    def _check_hard_limits(self) -> dict:
        limits = read_limits(self._session)
        if limits.get("margin_mode_default") != "ISOLATED":
            return self._item("hard_risk_limits_valid", "BLOCKING", "margin_mode_default != ISOLATED")
        boundary = False
        for key, (lo, hi) in HARD_BOUNDS.items():
            val = limits.get(key)
            if val is None:
                return self._item("hard_risk_limits_valid", "BLOCKING", f"{key} 缺失")
            try:
                num = validate_finite_number(val if not isinstance(val, bool) else val, field=key, min_val=lo, max_val=hi)
            except Exception:
                return self._item("hard_risk_limits_valid", "BLOCKING", f"{key} 非法或越界")
            if abs(num - lo) < 1e-12 or abs(num - hi) < 1e-12:
                boundary = True
        if boundary:
            return self._item("hard_risk_limits_valid", "WARNING", "存在红线边界值")
        return self._item("hard_risk_limits_valid", "PASS", "limits valid")

    def _check_reconciliation(self, account_id: int, trading_mode: str) -> dict:
        run = ReconciliationService(self._session, self._adapter).run_once(
            account_id=account_id, trading_mode=trading_mode, trigger_source="onboarding_dry_run",
            dry_run=True, acquire_lock=True,
        )
        if run.status == "failed" or run.severity == "CRITICAL":
            return self._item("initial_reconciliation", "BLOCKING", run.error_message or f"severity={run.severity}")
        if run.severity == "WARNING":
            return self._item("initial_reconciliation", "WARNING", "对账存在 WARNING 差异")
        return self._item("initial_reconciliation", "PASS", f"severity={run.severity}")

    def _check_kill_switch(self, account_id: int, trading_mode: str) -> dict:
        state = KillSwitchService(self._session).state()
        unresolved = (
            self._session.query(RiskEvent)
            .filter(RiskEvent.account_id == account_id)
            .filter(RiskEvent.trading_mode == trading_mode)
            .filter(RiskEvent.resolved.is_(False))
            .filter(RiskEvent.event_type.in_(["CIRCUIT_BREAKER_TRIGGERED", "UNREALIZED_PNL_CIRCUIT_BREAKER", "RECONCILIATION_CRITICAL"]))
            .count()
        )
        if state == "paused" or unresolved:
            return self._item("kill_switch_and_breaker_state", "WARNING", f"kill_switch={state} unresolved={unresolved}")
        return self._item("kill_switch_and_breaker_state", "PASS", "active")
