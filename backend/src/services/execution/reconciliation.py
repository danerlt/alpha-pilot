"""持仓与挂单对账引擎。"""
from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.common.enums import OrderStatus, PositionStatus
from src.common.exception.errors import BusinessRuleException, ServiceException
from src.common.response.response_code import ErrorCode
from src.core.exchange.adapter import ExchangeAdapter
from src.models.account import AccountSnapshot
from src.models.audit_log import AuditLog
from src.models.order import Order
from src.models.position import Position
from src.models.reconciliation import ReconciliationItem, ReconciliationRun
from src.models.risk_event import RiskEvent
from src.models.symbol_config import SymbolConfig
from src.services.execution.order_executor import OrderExecutor
from src.services.execution.protective_stop_loss import (
    ProtectiveStopLossService,
    is_protective_sl_order,
)
from src.utils.log import get_logger

logger = get_logger(__name__)

WHITELIST_SYMBOLS = ("BTCUSDT", "ETHUSDT")
BASE_ASSETS = {"BTCUSDT": "BTC", "ETHUSDT": "ETH"}
SEVERITY_RANK = {"NONE": 0, "INFO": 1, "WARNING": 2, "CRITICAL": 3}
LOCK_TTL_SECONDS = 55
RUN_TIMEOUT_SECONDS = 45.0
_PROCESS_LOCKS: dict[str, threading.Lock] = {}
_PROCESS_GUARD = threading.Lock()
_FAIL_STREAK: dict[tuple[int, str], int] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lock_key(trading_mode: str, account_id: int) -> str:
    return f"alphapilot:lock:reconcile:{trading_mode}:{account_id}"


class _ReconcileLock:
    def __init__(self, trading_mode: str, account_id: int):
        self.key = _lock_key(trading_mode, account_id)
        self.token = uuid.uuid4().hex
        self._redis = None
        self._local: threading.Lock | None = None

    def acquire(self) -> bool:
        try:
            from src.utils.redis import get_redis_client

            client = get_redis_client()
            client.ping()
            ok = bool(client.set(self.key, self.token, nx=True, ex=LOCK_TTL_SECONDS))
            if ok:
                self._redis = client
            return ok
        except Exception:
            with _PROCESS_GUARD:
                lock = _PROCESS_LOCKS.setdefault(self.key, threading.Lock())
            got = lock.acquire(blocking=False)
            if got:
                self._local = lock
            return got

    def release(self) -> None:
        if self._redis is not None:
            try:
                current = self._redis.get(self.key)
                if current == self.token:
                    self._redis.delete(self.key)
            except Exception:
                logger.warning("reconcile redis lock release failed key=%s", self.key)
        if self._local is not None:
            try:
                self._local.release()
            except RuntimeError:
                pass


def _filters_for(session: Session, symbol: str, market_type: str) -> tuple[float, float]:
    cfg = (
        session.query(SymbolConfig)
        .filter(SymbolConfig.symbol == symbol)
        .filter(SymbolConfig.market_type == market_type)
        .first()
    )
    step = float(cfg.step_size) if cfg is not None and cfg.step_size else 1e-8
    min_qty = float(cfg.min_qty) if cfg is not None and cfg.min_qty is not None else 0.0
    return step, min_qty


def _is_dust(qty: float, ref_price: float, min_qty: float) -> bool:
    if ref_price <= 0:
        return False
    return qty < max(min_qty, 1e-8) and qty * ref_price < 5.0


def _qty_match_tol(step_size: float, local_qty: float, exch_qty: float) -> float:
    qty_abs_tol = max(step_size, 1e-8)
    qty_rel_tol = 0.001
    return max(qty_abs_tol, qty_rel_tol * max(local_qty, exch_qty))


class ReconciliationService:
    def __init__(self, session: Session, adapter: ExchangeAdapter):
        self._session = session
        self._adapter = adapter

    def run_once(
        self,
        *,
        account_id: int,
        trading_mode: str,
        trigger_source: str,
        dry_run: bool = False,
        triggered_by_user_id: int | None = None,
        acquire_lock: bool = True,
        raise_on_lock_conflict: bool = False,
    ) -> ReconciliationRun:
        if self._adapter.trading_mode != trading_mode:
            raise ServiceException("adapter trading_mode mismatch", ErrorCode.CONFLICT)
        lock = _ReconcileLock(trading_mode, account_id) if acquire_lock else None
        if lock is not None and not lock.acquire():
            if raise_on_lock_conflict:
                raise BusinessRuleException("对账任务正在运行", ErrorCode.CONFLICT)
            logger.info("reconcile skipped; lock held mode=%s account=%s", trading_mode, account_id)
            skipped = ReconciliationRun(
                account_id=account_id, trading_mode=trading_mode, trigger_source=trigger_source,
                triggered_by_user_id=triggered_by_user_id, dry_run=dry_run, status="failed",
                severity="NONE", started_at=_now(), finished_at=_now(), error_message="lock_held",
            )
            return skipped

        run = ReconciliationRun(
            account_id=account_id, trading_mode=trading_mode, trigger_source=trigger_source,
            triggered_by_user_id=triggered_by_user_id, dry_run=dry_run, status="running",
            severity="NONE", started_at=_now(), resolved=True,
        )
        self._session.add(run)
        self._session.flush()
        deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
        items: list[ReconciliationItem] = []
        try:
            if time.monotonic() > deadline:
                raise TimeoutError("reconciliation timeout")
            spot_bals = self._adapter.get_spot_balances(["BTC", "ETH", "USDT"], raise_on_error=True)
            fut_pos = self._adapter.get_futures_positions(list(WHITELIST_SYMBOLS), raise_on_error=True)
            spot_orders = self._adapter.list_open_orders(market_type="SPOT", raise_on_error=True)
            fut_orders = self._adapter.list_open_orders(market_type="USDM_PERP", raise_on_error=True)
            if time.monotonic() > deadline:
                raise TimeoutError("reconciliation timeout")
            items.extend(self._compare_futures(run, account_id, trading_mode, fut_pos))
            items.extend(self._compare_spot(run, account_id, trading_mode, spot_bals))
            items.extend(self._compare_orders(run, account_id, trading_mode, spot_orders + fut_orders, fut_pos, spot_bals, dry_run=dry_run))
            for item in items:
                self._session.add(item)
            severity = "NONE"
            for item in items:
                if SEVERITY_RANK.get(item.severity, 0) > SEVERITY_RANK.get(severity, 0):
                    severity = item.severity
            run.status = "completed"
            run.severity = severity
            run.discrepancy_count = len(items)
            run.critical_count = sum(1 for i in items if i.severity == "CRITICAL")
            run.resolved = run.critical_count == 0
            run.finished_at = _now()
            run.summary_json = {
                "local_positions": self._count_open(account_id, trading_mode),
                "exchange_futures": len(fut_pos),
                "open_orders": len(spot_orders) + len(fut_orders),
            }
            self._session.flush()
            self._after_completed(run, dry_run=dry_run)
            _FAIL_STREAK[(account_id, trading_mode)] = 0
        except Exception as exc:
            run.status = "failed"
            run.severity = "NONE"
            run.error_message = str(exc)[:500]
            run.finished_at = _now()
            run.resolved = True
            self._session.flush()
            streak = _FAIL_STREAK.get((account_id, trading_mode), 0) + 1
            _FAIL_STREAK[(account_id, trading_mode)] = streak
            if trigger_source == "scheduler" and streak >= 3:
                self._dedup_risk(account_id, trading_mode, "RECONCILIATION_WARNING", f"连续 {streak} 次对账失败")
            logger.warning("reconciliation failed mode=%s err=%s", trading_mode, exc)
        finally:
            if lock is not None:
                lock.release()
        return run

    def acknowledge(self, *, run_id: int, account_id: int, trading_mode: str, confirmation: str, reason: str, operator_user_id: int) -> dict:
        if confirmation != "CONFIRM RECONCILIATION RESOLVED":
            raise BusinessRuleException("确认口令不匹配", ErrorCode.VALIDATION_ERROR)
        if not reason or not (4 <= len(reason) <= 500):
            raise BusinessRuleException("reason 长度必须在 [4, 500]", ErrorCode.VALIDATION_ERROR)
        run = self._session.get(ReconciliationRun, run_id)
        if run is None or run.trading_mode != trading_mode or run.account_id != account_id:
            raise BusinessRuleException("对账批次不存在", ErrorCode.NOT_FOUND)
        if run.status == "failed":
            raise BusinessRuleException("失败对账批次不能作为解除依据", ErrorCode.RECONCILIATION_BLOCKED)
        if run.resolved:
            return {"run_id": run.id, "resolved": True, "reverify_run_id": None, "resolved_at": run.resolved_at.isoformat() if run.resolved_at else None}
        reverify = self.run_once(
            account_id=account_id, trading_mode=trading_mode, trigger_source="ack_reverify",
            dry_run=False, triggered_by_user_id=operator_user_id, raise_on_lock_conflict=True,
        )
        if reverify.status != "completed" or int(reverify.critical_count or 0) > 0:
            raise BusinessRuleException("复核未通过，禁止解除对账阻断", ErrorCode.RECONCILIATION_BLOCKED)
        now = _now()
        run.resolved = True
        run.resolved_by_user_id = operator_user_id
        run.resolved_at = now
        run.resolve_reason = reason
        events = (
            self._session.query(RiskEvent)
            .filter(RiskEvent.account_id == account_id)
            .filter(RiskEvent.trading_mode == trading_mode)
            .filter(RiskEvent.event_type == "RECONCILIATION_CRITICAL")
            .filter(RiskEvent.resolved.is_(False))
            .all()
        )
        for ev in events:
            ev.resolved = True
            ev.resolved_at = now
        self._session.add(AuditLog(
            account_id=account_id, user_id=operator_user_id, action="reconciliation_acknowledged",
            resource_type="reconciliation", resource_id=str(run.id),
            after_json={"reason": reason, "reverify_run_id": reverify.id},
        ))
        self._session.flush()
        return {"run_id": run.id, "resolved": True, "reverify_run_id": reverify.id, "resolved_at": now.isoformat()}

    def cleanup_history(self) -> int:
        now = _now()
        none_cut = now - timedelta(days=14)
        other_cut = now - timedelta(days=90)
        deleted = 0
        none_runs = (
            self._session.query(ReconciliationRun)
            .filter(ReconciliationRun.severity == "NONE")
            .filter(ReconciliationRun.status == "completed")
            .filter(ReconciliationRun.started_at < none_cut)
            .all()
        )
        other_runs = (
            self._session.query(ReconciliationRun)
            .filter(ReconciliationRun.severity.in_(["INFO", "WARNING"]))
            .filter(ReconciliationRun.started_at < other_cut)
            .all()
        )
        failed_runs = (
            self._session.query(ReconciliationRun)
            .filter(ReconciliationRun.status == "failed")
            .filter(ReconciliationRun.started_at < other_cut)
            .all()
        )
        for run in [*none_runs, *other_runs, *failed_runs]:
            if run.severity == "CRITICAL":
                continue
            self._session.execute(delete(ReconciliationItem).where(ReconciliationItem.run_id == run.id))
            self._session.delete(run)
            deleted += 1
        self._session.flush()
        return deleted

    def _count_open(self, account_id: int, trading_mode: str) -> int:
        return len(
            self._session.execute(
                select(Position).where(
                    Position.account_id == account_id,
                    Position.trading_mode == trading_mode,
                    Position.status == PositionStatus.OPEN.value,
                )
            ).scalars().all()
        )

    def _open_positions(self, account_id: int, trading_mode: str, market_type: str) -> list[Position]:
        return list(
            self._session.execute(
                select(Position).where(
                    Position.account_id == account_id,
                    Position.trading_mode == trading_mode,
                    Position.status == PositionStatus.OPEN.value,
                    Position.market_type == market_type,
                )
            ).scalars().all()
        )

    def _ref_price(self, symbol: str, market_type: str) -> float:
        try:
            if market_type != "SPOT":
                metrics = self._adapter.get_futures_metrics(symbol)
                if metrics and metrics.mark_price:
                    return float(metrics.mark_price)
            return float(self._adapter.get_ticker(symbol, market_type=market_type).price)
        except Exception:
            return 0.0

    def _item(self, run: ReconciliationRun, **kwargs) -> ReconciliationItem:
        return ReconciliationItem(
            run_id=run.id, account_id=run.account_id, trading_mode=run.trading_mode, **kwargs,
        )

    def _compare_futures(self, run, account_id, trading_mode, fut_pos) -> list[ReconciliationItem]:
        items: list[ReconciliationItem] = []
        local = self._open_positions(account_id, trading_mode, "USDM_PERP")
        local_map = {(p.symbol, p.position_side or p.side or "LONG"): p for p in local}
        exch_map = {}
        for row in fut_pos:
            step, min_qty = _filters_for(self._session, row.symbol, "USDM_PERP")
            ref = row.mark_price or self._ref_price(row.symbol, "USDM_PERP")
            if _is_dust(row.quantity, ref, min_qty):
                continue
            exch_map[(row.symbol, row.position_side)] = row
        keys = set(local_map) | set(exch_map)
        hard_cap = 5.0
        from src.cruds.account_entity_crud import risk_profile_crud
        profile = risk_profile_crud.find_active(self._session, account_id=account_id)
        if profile is not None:
            hard_cap = float(profile.max_leverage_crypto or 5)
        seen_dir = set()
        for symbol, side in keys:
            lp = local_map.get((symbol, side))
            ep = exch_map.get((symbol, side))
            opp_local = local_map.get((symbol, "SHORT" if side == "LONG" else "LONG"))
            opp_exch = exch_map.get((symbol, "SHORT" if side == "LONG" else "LONG"))
            if lp is None and ep is not None:
                dtype = "DIRECTION_MISMATCH" if opp_local is not None else "EXCHANGE_ONLY_POSITION"
                items.append(self._item(run, category="FUTURES_POSITION", symbol=symbol, market_type="USDM_PERP", discrepancy_type=dtype, severity="CRITICAL", exchange_snapshot_json=ep.model_dump(), detail=f"{dtype}:{symbol}:{side}"))
                seen_dir.add(symbol)
                continue
            if lp is not None and ep is None:
                dtype = "DIRECTION_MISMATCH" if opp_exch is not None else "LOCAL_ONLY_POSITION"
                items.append(self._item(run, category="FUTURES_POSITION", symbol=symbol, market_type="USDM_PERP", discrepancy_type=dtype, severity="CRITICAL", local_snapshot_json={"qty": float(lp.quantity), "side": side}, detail=f"{dtype}:{symbol}:{side}"))
                continue
            if lp is None or ep is None:
                continue
            if ep.margin_mode != "ISOLATED":
                items.append(self._item(run, category="FUTURES_POSITION", symbol=symbol, market_type="USDM_PERP", discrepancy_type="MARGIN_MODE_VIOLATION", severity="CRITICAL", exchange_snapshot_json=ep.model_dump(), detail="margin_mode != ISOLATED"))
            if ep.leverage > hard_cap:
                items.append(self._item(run, category="FUTURES_POSITION", symbol=symbol, market_type="USDM_PERP", discrepancy_type="LEVERAGE_EXCEEDS_HARD_CAP", severity="CRITICAL", detail=f"leverage={ep.leverage}>{hard_cap}"))
            elif abs(float(lp.leverage or 0) - ep.leverage) > 0.01:
                items.append(self._item(run, category="FUTURES_POSITION", symbol=symbol, market_type="USDM_PERP", discrepancy_type="LEVERAGE_DRIFT", severity="WARNING", detail="leverage drift"))
            step, _ = _filters_for(self._session, symbol, "USDM_PERP")
            local_qty = float(lp.quantity)
            exch_qty = float(ep.quantity)
            tol = _qty_match_tol(step, local_qty, exch_qty)
            delta = abs(local_qty - exch_qty)
            if delta > tol:
                rel = delta / max(local_qty, exch_qty) if max(local_qty, exch_qty) > 0 else 0.0
                sev = "CRITICAL" if rel > 0.05 else "WARNING"
                dtype = "QTY_DRIFT_MAJOR" if rel > 0.05 else "QTY_DRIFT_MINOR"
                items.append(self._item(run, category="FUTURES_POSITION", symbol=symbol, market_type="USDM_PERP", discrepancy_type=dtype, severity=sev, delta_qty=delta, detail=f"qty drift {delta}"))
            if ep.entry_price > 0 and abs(float(lp.entry_price) - ep.entry_price) / ep.entry_price > 0.01:
                items.append(self._item(run, category="FUTURES_POSITION", symbol=symbol, market_type="USDM_PERP", discrepancy_type="ENTRY_PRICE_DRIFT", severity="WARNING", detail="entry drift"))
        return items

    def _compare_spot(self, run, account_id, trading_mode, spot_bals) -> list[ReconciliationItem]:
        items: list[ReconciliationItem] = []
        bal_map = {b.asset: b for b in spot_bals}
        local_spot = self._open_positions(account_id, trading_mode, "SPOT")
        for symbol, base in BASE_ASSETS.items():
            local_qty = sum(float(p.quantity) for p in local_spot if p.symbol == symbol)
            exch = bal_map.get(base)
            exch_qty = float(exch.total) if exch is not None else 0.0
            step, min_qty = _filters_for(self._session, symbol, "SPOT")
            ref = self._ref_price(symbol, "SPOT")
            if local_qty > 0 and exch_qty < local_qty - _qty_match_tol(step, local_qty, exch_qty):
                gap = (local_qty - exch_qty) / local_qty
                sev = "CRITICAL" if gap > 0.05 else "WARNING"
                dtype = "SPOT_BALANCE_SHORTFALL" if gap > 0.05 else "SPOT_BALANCE_SHORTFALL_MINOR"
                items.append(self._item(run, category="SPOT_BALANCE", symbol=base, market_type="SPOT", discrepancy_type=dtype, severity=sev, delta_qty=local_qty - exch_qty, detail=dtype))
            surplus = exch_qty - local_qty
            if surplus > _qty_match_tol(step, local_qty, exch_qty) and surplus * max(ref, 0) >= 5.0:
                notional = surplus * ref
                sev = "CRITICAL" if notional >= 50.0 else "WARNING"
                dtype = "SPOT_BALANCE_SURPLUS_MAJOR" if notional >= 50.0 else "SPOT_BALANCE_SURPLUS_MINOR"
                items.append(self._item(run, category="SPOT_BALANCE", symbol=base, market_type="SPOT", discrepancy_type=dtype, severity=sev, delta_qty=surplus, delta_notional_usdt=notional, detail=dtype))
            elif _is_dust(exch_qty, ref, min_qty) and local_qty == 0 and exch_qty > 0:
                items.append(self._item(run, category="SPOT_BALANCE", symbol=base, market_type="SPOT", discrepancy_type="DUST_IGNORED", severity="INFO", detail="dust ignored"))
        usdt = bal_map.get("USDT")
        snap = (
            self._session.query(AccountSnapshot)
            .filter(AccountSnapshot.account_id == account_id)
            .filter(AccountSnapshot.trading_mode == trading_mode)
            .order_by(AccountSnapshot.snapshot_at.desc())
            .first()
        )
        if usdt is not None and snap is not None and snap.spot_balance_usdt is not None:
            exch_usdt = float(usdt.total)
            snap_usdt = float(snap.spot_balance_usdt)
            denom = max(exch_usdt, snap_usdt, 1.0)
            if abs(exch_usdt - snap_usdt) / denom > 0.10 and abs(exch_usdt - snap_usdt) > 20.0:
                items.append(self._item(run, category="SPOT_BALANCE", symbol="USDT", market_type="SPOT", discrepancy_type="QUOTE_BALANCE_SYNC_HINT", severity="INFO", detail="quote balance hint"))
        return items

    def _compare_orders(self, run, account_id, trading_mode, exch_orders, fut_pos, spot_bals, *, dry_run: bool) -> list[ReconciliationItem]:
        items: list[ReconciliationItem] = []
        local_orders = list(
            self._session.execute(
                select(Order).where(
                    Order.account_id == account_id,
                    Order.trading_mode == trading_mode,
                    Order.status.in_([OrderStatus.PENDING.value, OrderStatus.PARTIALLY_FILLED.value]),
                )
            ).scalars().all()
        )
        local_by_ex = {o.binance_order_id: o for o in local_orders if o.binance_order_id}
        exch_by_id = {o.exchange_order_id: o for o in exch_orders}
        live_fut = {(p.symbol, p.position_side): p.quantity for p in fut_pos}
        spot_qty = {b.asset: b.total for b in spot_bals}

        for local in local_orders:
            if not local.binance_order_id:
                continue
            if local.binance_order_id in exch_by_id:
                exch = exch_by_id[local.binance_order_id]
                step, _ = _filters_for(self._session, local.symbol, local.market_type or "SPOT")
                if abs(float(local.filled_quantity or 0) - float(exch.filled_quantity or 0)) > _qty_match_tol(step, float(local.quantity), float(exch.requested_quantity)):
                    if float(exch.filled_quantity or 0) > float(local.filled_quantity or 0) and not dry_run:
                        if is_protective_sl_order(local):
                            ProtectiveStopLossService(self._session, self._adapter).settle_protective_order(local, exch)
                        local.filled_quantity = exch.filled_quantity
                        items.append(self._item(run, category="OPEN_ORDER", symbol=local.symbol, market_type=local.market_type or "SPOT", discrepancy_type="SYNCED_ORDER", severity="INFO", auto_action="SYNCED_ORDER", detail="synced fill qty"))
                if abs(float(local.quantity) - float(exch.requested_quantity)) > 1e-12 or local.side != exch.side:
                    items.append(self._item(run, category="OPEN_ORDER", symbol=local.symbol, market_type=local.market_type or "SPOT", discrepancy_type="ORDER_ATTR_DRIFT", severity="WARNING", detail="order attr drift"))
                continue
            try:
                remote = self._adapter.get_order(local.symbol, local.binance_order_id, market_type=local.market_type or "SPOT")
            except Exception:
                items.append(self._item(run, category="OPEN_ORDER", symbol=local.symbol, market_type=local.market_type or "SPOT", discrepancy_type="ORDER_STATUS_UNKNOWN", severity="WARNING", detail="get_order failed"))
                continue
            if remote.status in {"FILLED", "CANCELED", "EXPIRED", "REJECTED"}:
                if not dry_run:
                    if is_protective_sl_order(local):
                        ProtectiveStopLossService(self._session, self._adapter).settle_protective_order(local, remote)
                    OrderExecutor(self._session, self._adapter).reconcile_open_orders(trading_mode=trading_mode, account_id=account_id)
                    if is_protective_sl_order(local) and local.position_id:
                        ProtectiveStopLossService(self._session, self._adapter).settle_protective_order(local, remote)
                items.append(self._item(run, category="OPEN_ORDER", symbol=local.symbol, market_type=local.market_type or "SPOT", discrepancy_type="SYNCED_ORDER", severity="INFO", auto_action="SYNCED_ORDER", detail=f"synced terminal {remote.status}"))
            else:
                items.append(self._item(run, category="OPEN_ORDER", symbol=local.symbol, market_type=local.market_type or "SPOT", discrepancy_type="ORDER_STATUS_UNKNOWN", severity="WARNING", detail=f"unexpected status {remote.status}"))

        for exch in exch_orders:
            if exch.exchange_order_id in local_by_ex:
                continue
            cid = exch.client_order_id or ""
            is_sl = cid.startswith("ap_sl_")
            if is_sl:
                side = exch.position_side or ("LONG" if exch.side == "SELL" else "SHORT")
                live = 0.0
                if (exch.market_type or "SPOT") == "SPOT":
                    live = float(spot_qty.get(exch.symbol.replace("USDT", ""), 0.0))
                else:
                    live = float(live_fut.get((exch.symbol, side), 0.0))
                step, min_qty = _filters_for(self._session, exch.symbol, exch.market_type or "SPOT")
                ref = self._ref_price(exch.symbol, exch.market_type or "SPOT")
                if live <= 0 or _is_dust(live, ref, min_qty):
                    if dry_run:
                        items.append(self._item(run, category="PROTECTIVE_SL", symbol=exch.symbol, market_type=exch.market_type or "SPOT", discrepancy_type="ORPHAN_STOP_LOSS_CLEANED", severity="WARNING", detail="dry_run orphan sl"))
                        continue
                    try:
                        self._adapter.cancel_order(exch.symbol, exch.exchange_order_id, market_type=exch.market_type or "SPOT")
                        self._session.add(AuditLog(account_id=account_id, user_id=None, action="reconcile_cancel_orphan_sl", resource_type="order", resource_id=exch.exchange_order_id, after_json={"client_order_id": cid}))
                        items.append(self._item(run, category="PROTECTIVE_SL", symbol=exch.symbol, market_type=exch.market_type or "SPOT", discrepancy_type="ORPHAN_STOP_LOSS_CLEANED", severity="WARNING", auto_action="CANCELLED_ORPHAN_SL", detail="cancelled orphan sl"))
                    except Exception as cancel_exc:
                        if "-2011" in str(cancel_exc):
                            items.append(self._item(run, category="PROTECTIVE_SL", symbol=exch.symbol, market_type=exch.market_type or "SPOT", discrepancy_type="ORPHAN_STOP_LOSS_CLEANED", severity="WARNING", auto_action="CANCELLED_ORPHAN_SL", detail="orphan already gone"))
                        else:
                            items.append(self._item(run, category="PROTECTIVE_SL", symbol=exch.symbol, market_type=exch.market_type or "SPOT", discrepancy_type="ORPHAN_STOP_LOSS_CANCEL_FAILED", severity="CRITICAL", detail=str(cancel_exc)[:200]))
                continue
            items.append(self._item(run, category="OPEN_ORDER", symbol=exch.symbol, market_type=exch.market_type or "SPOT", discrepancy_type="UNKNOWN_EXCHANGE_ORDER", severity="CRITICAL", exchange_snapshot_json=exch.model_dump(), detail="unknown exchange order"))
        return items

    def _after_completed(self, run: ReconciliationRun, *, dry_run: bool) -> None:
        if dry_run:
            return
        if run.severity == "WARNING":
            self._dedup_risk(run.account_id, run.trading_mode, "RECONCILIATION_WARNING", f"run={run.id}")
        if run.severity == "CRITICAL":
            run.resolved = False
            self._dedup_risk(run.account_id, run.trading_mode, "RECONCILIATION_CRITICAL", f"run={run.id}")
            self._session.flush()

    def _dedup_risk(self, account_id: int, trading_mode: str, event_type: str, description: str) -> None:
        existing = (
            self._session.query(RiskEvent)
            .filter(RiskEvent.account_id == account_id)
            .filter(RiskEvent.trading_mode == trading_mode)
            .filter(RiskEvent.event_type == event_type)
            .filter(RiskEvent.resolved.is_(False))
            .first()
        )
        if existing is not None:
            return
        self._session.add(RiskEvent(
            account_id=account_id, trading_mode=trading_mode, event_type=event_type,
            triggered_at=_now(), description=description, resolved=False,
        ))
        self._session.flush()
