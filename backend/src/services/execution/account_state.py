"""AccountStateService — 账户余额/持仓/PnL 同步, 写 account_snapshots 表。

V0.1: 从 ExchangeAdapter 拿 USDT 可用余额; 从 positions 表加总未实现盈亏;
从 trades 表加总今日已实现盈亏。total = available + sum(market_value of open positions)。
"""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.enums import PositionStatus
from src.core.exchange.adapter import ExchangeAdapter
from src.models.account import AccountSnapshot
from src.models.position import Position
from src.models.trade import Trade
from src.services.events.contracts import AccountSnapshotTaken
from src.services.events.outbox import OutboxWriter

logger = logging.getLogger(__name__)


class AccountStateService:
    def __init__(
        self,
        session: Session,
        adapter: ExchangeAdapter,
        outbox: OutboxWriter | None = None,
    ):
        self._session = session
        self._adapter = adapter
        self._outbox = outbox

    def sync_snapshot(
        self, *, account_id: int, trading_mode: str,
    ) -> AccountSnapshot:
        """拉余额 + 计算未实现/已实现 PnL → 写 account_snapshots 行。"""
        available = float(self._adapter.get_balance("USDT"))
        wallet = None
        try:
            wallet = self._adapter.get_futures_wallet()
        except Exception:
            wallet = None
        futures_wallet = float(wallet.wallet_usdt) if wallet is not None else 0.0
        futures_available = float(wallet.available_usdt) if wallet is not None else 0.0
        futures_margin_used = float(wallet.margin_used) if wallet is not None else 0.0

        # 未实现 PnL: positions.unrealized_pnl 加总
        open_positions = self._session.execute(
            select(Position).where(
                Position.account_id == account_id,
                Position.trading_mode == trading_mode,
                Position.status == PositionStatus.OPEN.value,
            )
        ).scalars().all()
        unrealized = sum(float(p.unrealized_pnl or 0) for p in open_positions)
        futures_unrealized = sum(
            float(p.unrealized_pnl or 0) for p in open_positions if (p.market_type or "SPOT") != "SPOT"
        )
        # 现货市值; 合约保证金占用计入权益, 避免把名义本金重复加总
        market_value = sum(
            float(p.quantity) * float(p.current_price or p.entry_price)
            for p in open_positions if (p.market_type or "SPOT") == "SPOT"
        )
        futures_margin_from_pos = sum(float(p.margin_usdt or 0) for p in open_positions if (p.market_type or "SPOT") != "SPOT")
        if futures_margin_used <= 0:
            futures_margin_used = futures_margin_from_pos

        # 今日已实现 PnL: closed_at 在今天 UTC 范围内的 trades pnl 加总。
        # 不用 cast(Date) 是因为 SQLite 单测下行为不一致；用闭区间 datetime
        # 同时兼容两种后端。
        today_utc = datetime.now(tz=timezone.utc).date()
        start_today = datetime.combine(today_utc, time.min, tzinfo=timezone.utc)
        end_today = start_today + timedelta(days=1)
        today_trades = self._session.execute(
            select(Trade).where(
                Trade.account_id == account_id,
                Trade.trading_mode == trading_mode,
                Trade.closed_at >= start_today,
                Trade.closed_at < end_today,
            )
        ).scalars().all()
        realized = sum(float(t.pnl or 0) for t in today_trades)
        from src.services.execution.funding_service import FundingService
        funding_today = FundingService(self._session, self._adapter).today_pnl(
            trading_mode=trading_mode, account_id=account_id,
        )
        daily_pnl = realized + funding_today

        total = available + market_value + futures_wallet + futures_unrealized
        daily_pnl_pct = (daily_pnl / total) if total > 0 else 0.0

        snap = AccountSnapshot(
            account_id=account_id,
            trading_mode=trading_mode,
            snapshot_at=datetime.now(tz=timezone.utc),
            total_balance_usdt=total,
            available_balance_usdt=available + futures_available,
            unrealized_pnl=unrealized,
            daily_pnl=daily_pnl,
            daily_pnl_pct=daily_pnl_pct,
            spot_balance_usdt=available,
            futures_wallet_usdt=futures_wallet,
            futures_margin_used=futures_margin_used,
            futures_unrealized_pnl=futures_unrealized,
            total_equity_usdt=total,
            funding_pnl_today=funding_today,
        )
        self._session.add(snap)
        self._session.flush()

        # account.snapshot 事件 (webapp 架构 B2): 驱动前端权益曲线实时生长
        if self._outbox is not None:
            self._outbox.record(
                self._session,
                aggregate_type="account_snapshot", aggregate_id=snap.id,
                event=AccountSnapshotTaken(
                    total_balance_usdt=float(snap.total_balance_usdt),
                    available_balance_usdt=float(snap.available_balance_usdt),
                    unrealized_pnl=float(snap.unrealized_pnl),
                    daily_pnl=float(snap.daily_pnl),
                    daily_pnl_pct=float(snap.daily_pnl_pct),
                    snapshot_at=snap.snapshot_at,
                ),
                account_id=account_id, trading_mode=trading_mode,
                trace_id=f"account_sync:{trading_mode}:{snap.id}",
            )
        return snap

    def get_current_balance_usdt(
        self, *, account_id: int, trading_mode: str,
    ) -> float:
        """读 account_snapshots 最新一行的 total_balance_usdt; 无则 0。"""
        snap = self._session.execute(
            select(AccountSnapshot).where(
                AccountSnapshot.account_id == account_id,
                AccountSnapshot.trading_mode == trading_mode,
            ).order_by(AccountSnapshot.snapshot_at.desc()).limit(1)
        ).scalars().first()
        return float(snap.total_balance_usdt) if snap else 0.0

    def get_daily_pnl(
        self, *, account_id: int, trading_mode: str,
    ) -> tuple[float, float]:
        """返回 (daily_pnl, daily_pnl_pct), 取最新 snapshot。"""
        snap = self._session.execute(
            select(AccountSnapshot).where(
                AccountSnapshot.account_id == account_id,
                AccountSnapshot.trading_mode == trading_mode,
            ).order_by(AccountSnapshot.snapshot_at.desc()).limit(1)
        ).scalars().first()
        if snap is None:
            return 0.0, 0.0
        return float(snap.daily_pnl), float(snap.daily_pnl_pct)
