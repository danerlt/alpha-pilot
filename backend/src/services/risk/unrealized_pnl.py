"""未实现盈亏硬风控：计算、预警、熔断与人工解除迟滞。"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.enums import PositionStatus
from src.common.response.response_code import ErrorCode
from src.core.exchange.adapter import ExchangeAdapter
from src.cruds.account_entity_crud import risk_profile_crud
from src.models.account import AccountSnapshot
from src.models.order import Order
from src.models.position import Position
from src.models.risk_event import RiskEvent
from src.services.execution.protective_stop_loss import ProtectiveStopLossService
from src.utils.log import get_logger

logger = get_logger(__name__)

MARKET_DATA_MAX_AGE_SECONDS = 120
BREAKER_EVENT = "UNREALIZED_PNL_CIRCUIT_BREAKER"
WARN_EVENT = "UNREALIZED_PNL_WARNING"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _age_ok(ts: datetime | None) -> bool:
    if ts is None:
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (_now() - ts).total_seconds() <= MARKET_DATA_MAX_AGE_SECONDS


class UnrealizedPnlRiskService:
    def __init__(self, session: Session, adapter: ExchangeAdapter):
        self._session = session
        self._adapter = adapter

    def evaluate(self, *, account_id: int, trading_mode: str, refresh_prices: bool = True) -> dict:
        if self._adapter.trading_mode != trading_mode:
            from src.common.exception.errors import ServiceException
            raise ServiceException("adapter trading_mode mismatch", ErrorCode.CONFLICT)
        profile = risk_profile_crud.find_active(self._session, account_id=account_id)
        limits = {
            "max_futures_isolated_unrealized_loss_pct": float(getattr(profile, "max_futures_isolated_unrealized_loss_pct", 0.30) if profile else 0.30),
            "max_spot_unrealized_loss_pct": float(getattr(profile, "max_spot_unrealized_loss_pct", 0.08) if profile else 0.08),
            "max_total_unrealized_loss_pct": float(getattr(profile, "max_total_unrealized_loss_pct", 0.03) if profile else 0.03),
            "max_total_equity_drawdown_pct": float(getattr(profile, "max_total_equity_drawdown_pct", 0.05) if profile else 0.05),
        }
        positions = list(
            self._session.execute(
                select(Position).where(
                    Position.account_id == account_id,
                    Position.trading_mode == trading_mode,
                    Position.status == PositionStatus.OPEN.value,
                )
            ).scalars().all()
        )
        any_stale = False
        futures_u = 0.0
        spot_u = 0.0
        max_fut = 0.0
        max_spot = 0.0
        spot_mv = 0.0
        for pos in positions:
            pos_stale = False
            market_type = pos.market_type or "SPOT"
            side = pos.position_side or pos.side or "LONG"
            qty = float(pos.quantity)
            entry = float(pos.entry_price)
            price = None
            if refresh_prices:
                price = self._refresh_price(pos)
            if price is None:
                cached = float(pos.mark_price or pos.current_price or 0) if market_type != "SPOT" else float(pos.current_price or 0)
                if cached > 0 and _age_ok(pos.price_updated_at):
                    price = cached
                else:
                    pos_stale = True
                    any_stale = True
                    price = cached if cached > 0 else entry
            if market_type != "SPOT":
                u = (price - entry) * qty if side == "LONG" else (entry - price) * qty
                if pos_stale:
                    prev = float(pos.unrealized_pnl or 0)
                    u = min(u, prev)
                futures_u += u
                margin_base = float(pos.margin_usdt) if pos.margin_usdt is not None and float(pos.margin_usdt) > 0 else (entry * qty) / max(float(pos.leverage or 1.0), 1.0)
                loss_pct = max(0.0, -u) / margin_base if margin_base > 0 else 0.0
                max_fut = max(max_fut, loss_pct)
                pos.unrealized_pnl = u
            else:
                if entry <= 0:
                    any_stale = True
                    self._dedup_risk(account_id, trading_mode, "MARKET_DATA_STALE", f"spot entry_price invalid pos={pos.id}")
                    continue
                u = (price - entry) * qty
                if pos_stale:
                    prev = float(pos.unrealized_pnl or 0)
                    u = min(u, prev)
                spot_u += u
                denom = entry * qty
                max_spot = max(max_spot, (max(0.0, -u) / denom) if denom > 0 else 0.0)
                spot_mv += qty * price
                pos.unrealized_pnl = u
        self._session.flush()

        try:
            bals = self._adapter.get_spot_balances(["USDT"], raise_on_error=True)
            usdt_total = float(bals[0].total) if bals else 0.0
        except Exception:
            any_stale = True
            usdt_total = 0.0
        wallet = self._adapter.get_futures_wallet()
        fut_wallet = float(wallet.wallet_usdt) if wallet is not None else 0.0
        total_u = futures_u + spot_u
        equity_live = usdt_total + spot_mv + fut_wallet + futures_u

        day_start = self._day_start_equity(account_id, trading_mode, equity_live)
        peak = self._peak_equity(account_id, trading_mode, day_start, equity_live)
        total_loss_pct = (max(0.0, -total_u) / day_start) if day_start > 0 else 0.0
        dd_pct = (max(0.0, peak - equity_live) / peak) if peak > 0 else 0.0

        metrics = {
            "max_single_futures_loss_pct": max_fut,
            "max_single_spot_loss_pct": max_spot,
            "total_unrealized_loss_pct": total_loss_pct,
            "total_equity_drawdown_pct": dd_pct,
        }
        warn = any(metrics[k] >= 0.60 * limits[self._limit_key(k)] for k in metrics)
        breach = any(metrics[k] >= limits[self._limit_key(k)] for k in metrics)
        breaker = self._active_breaker(account_id, trading_mode)
        state = "HALTED" if (breach or breaker is not None) else ("WARN" if warn else "NORMAL")
        return {
            "trading_mode": trading_mode,
            "metrics": metrics,
            "limits": limits,
            "hard_caps": {
                "max_futures_isolated_unrealized_loss_pct": 0.50,
                "max_spot_unrealized_loss_pct": 0.15,
                "max_total_unrealized_loss_pct": 0.05,
                "max_total_equity_drawdown_pct": 0.10,
            },
            "state": state,
            "market_data_stale": any_stale,
            "breaker_active": breaker is not None or breach,
            "active_breaker_event_id": breaker.id if breaker is not None else None,
            "total_equity_live": equity_live,
            "spot_usdt_total": usdt_total,
        }

    def monitor_and_act(self, *, account_id: int, trading_mode: str) -> dict:
        snap = self.evaluate(account_id=account_id, trading_mode=trading_mode, refresh_prices=False)
        if snap["market_data_stale"]:
            self._dedup_risk(account_id, trading_mode, "MARKET_DATA_STALE", "price_updated_at stale")
        metrics = snap["metrics"]
        limits = snap["limits"]
        warn = any(metrics[k] >= 0.60 * limits[self._limit_key(k)] for k in metrics)
        breach = any(metrics[k] >= limits[self._limit_key(k)] for k in metrics)
        if warn and not breach:
            self._dedup_risk(account_id, trading_mode, WARN_EVENT, str(metrics), window_seconds=300)
        if breach:
            self.trigger_breaker(account_id=account_id, trading_mode=trading_mode, metrics=metrics)
        return snap

    def trigger_breaker(self, *, account_id: int, trading_mode: str, metrics: dict) -> RiskEvent:
        existing = self._active_breaker(account_id, trading_mode)
        if existing is not None:
            return existing
        event = RiskEvent(
            account_id=account_id, trading_mode=trading_mode, event_type=BREAKER_EVENT,
            triggered_at=_now(), description=str(metrics)[:500], resolved=False,
        )
        self._session.add(event)
        self._session.flush()
        self._cancel_non_protective(account_id, trading_mode)
        self._ensure_protective(account_id, trading_mode)
        return event

    def can_resolve(self, *, account_id: int, trading_mode: str) -> bool:
        snap = self.evaluate(account_id=account_id, trading_mode=trading_mode, refresh_prices=True)
        metrics = snap["metrics"]
        limits = snap["limits"]
        return all(metrics[k] < 0.90 * limits[self._limit_key(k)] for k in metrics)

    def _limit_key(self, metric_key: str) -> str:
        return {
            "max_single_futures_loss_pct": "max_futures_isolated_unrealized_loss_pct",
            "max_single_spot_loss_pct": "max_spot_unrealized_loss_pct",
            "total_unrealized_loss_pct": "max_total_unrealized_loss_pct",
            "total_equity_drawdown_pct": "max_total_equity_drawdown_pct",
        }[metric_key]

    def _refresh_price(self, pos: Position) -> float | None:
        market_type = pos.market_type or "SPOT"
        try:
            if market_type != "SPOT":
                metrics = self._adapter.get_futures_metrics(pos.symbol)
                if metrics is None or metrics.mark_price is None:
                    return None
                px = float(metrics.mark_price)
                if px <= 0:
                    return None
                pos.mark_price = px
                pos.current_price = px
                pos.price_updated_at = _now()
                return px
            ticker = self._adapter.get_ticker(pos.symbol, market_type="SPOT")
            px = float(ticker.price)
            if px <= 0:
                return None
            pos.current_price = px
            pos.price_updated_at = _now()
            return px
        except Exception:
            return None

    def _day_start_equity(self, account_id: int, trading_mode: str, live: float) -> float:
        today = _now().date()
        start = datetime.combine(today, time.min, tzinfo=timezone.utc)
        row = (
            self._session.query(AccountSnapshot)
            .filter(AccountSnapshot.account_id == account_id)
            .filter(AccountSnapshot.trading_mode == trading_mode)
            .filter(AccountSnapshot.snapshot_at >= start)
            .filter(AccountSnapshot.total_balance_usdt > 0)
            .order_by(AccountSnapshot.snapshot_at.asc())
            .first()
        )
        if row is not None:
            return float(row.total_equity_usdt or row.total_balance_usdt)
        hist = (
            self._session.query(AccountSnapshot)
            .filter(AccountSnapshot.account_id == account_id)
            .filter(AccountSnapshot.trading_mode == trading_mode)
            .order_by(AccountSnapshot.snapshot_at.desc())
            .first()
        )
        if hist is not None:
            return float(hist.total_equity_usdt or hist.total_balance_usdt or live)
        return live

    def _peak_equity(self, account_id: int, trading_mode: str, day_start: float, live: float) -> float:
        today = _now().date()
        start = datetime.combine(today, time.min, tzinfo=timezone.utc)
        rows = (
            self._session.query(AccountSnapshot)
            .filter(AccountSnapshot.account_id == account_id)
            .filter(AccountSnapshot.trading_mode == trading_mode)
            .filter(AccountSnapshot.snapshot_at >= start)
            .all()
        )
        peak = day_start
        for r in rows:
            peak = max(peak, float(r.total_equity_usdt or r.total_balance_usdt or 0))
        return max(peak, live)

    def _active_breaker(self, account_id: int, trading_mode: str) -> RiskEvent | None:
        return (
            self._session.query(RiskEvent)
            .filter(RiskEvent.account_id == account_id)
            .filter(RiskEvent.trading_mode == trading_mode)
            .filter(RiskEvent.event_type == BREAKER_EVENT)
            .filter(RiskEvent.resolved.is_(False))
            .first()
        )

    def _dedup_risk(self, account_id: int, trading_mode: str, event_type: str, description: str, window_seconds: int | None = None) -> None:
        q = (
            self._session.query(RiskEvent)
            .filter(RiskEvent.account_id == account_id)
            .filter(RiskEvent.trading_mode == trading_mode)
            .filter(RiskEvent.event_type == event_type)
            .filter(RiskEvent.resolved.is_(False))
        )
        if window_seconds:
            q = q.filter(RiskEvent.triggered_at >= _now() - timedelta(seconds=window_seconds))
        if q.first() is not None:
            return
        self._session.add(RiskEvent(
            account_id=account_id, trading_mode=trading_mode, event_type=event_type,
            triggered_at=_now(), description=description[:500], resolved=False,
        ))
        self._session.flush()

    def _cancel_non_protective(self, account_id: int, trading_mode: str) -> None:
        try:
            spot = self._adapter.list_open_orders(market_type="SPOT", raise_on_error=True)
            fut = self._adapter.list_open_orders(market_type="USDM_PERP", raise_on_error=True)
        except Exception as exc:
            logger.warning("upnl breaker list_open_orders failed: %s", exc)
            self._dedup_risk(account_id, trading_mode, "UNREALIZED_PNL_CANCEL_FAILED", str(exc)[:500])
            return
        local_sl_ids = {
            o.binance_order_id
            for o in self._session.execute(
                select(Order).where(
                    Order.account_id == account_id,
                    Order.trading_mode == trading_mode,
                    Order.is_protective_sl.is_(True),
                )
            ).scalars().all()
            if o.binance_order_id
        }
        for order in [*spot, *fut]:
            cid = order.client_order_id or ""
            if order.exchange_order_id in local_sl_ids or cid.startswith("ap_sl_"):
                continue
            try:
                self._adapter.cancel_order(order.symbol, order.exchange_order_id, market_type=order.market_type or "SPOT")
            except Exception as exc:
                logger.warning("cancel non-protective failed oid=%s err=%s", order.exchange_order_id, exc)
                self._dedup_risk(account_id, trading_mode, "UNREALIZED_PNL_CANCEL_FAILED", str(exc)[:500])

    def _ensure_protective(self, account_id: int, trading_mode: str) -> None:
        positions = list(
            self._session.execute(
                select(Position).where(
                    Position.account_id == account_id,
                    Position.trading_mode == trading_mode,
                    Position.status == PositionStatus.OPEN.value,
                )
            ).scalars().all()
        )
        svc = ProtectiveStopLossService(self._session, self._adapter)
        for pos in positions:
            if pos.sl_protection_status != "PROTECTED" or not pos.sl_exchange_order_id:
                svc.ensure_stop_loss(pos)
