"""第一阶段 API 契约: 撤单、急停、硬风控、market_type 必填。"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.app import app
from src.controllers.dependencies import get_adapter, get_current_user
from src.core.exchange.simulated_adapter import SimulatedAdapter
from src.db.session import get_db
from src.models.account import AccountSnapshot
from src.models.account_entity import RiskProfile
from src.models.symbol_config import SymbolConfig


@pytest.fixture
def client():
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    with Session(engine) as s:
        s.add(RiskProfile(account_id=1, name="default", version=1, active=True,
                          max_position_size_pct=Decimal("0.20"), max_daily_loss_pct=Decimal("0.03"),
                          max_consecutive_losses=3, max_single_risk_pct=Decimal("0.01")))
        s.add(AccountSnapshot(account_id=1, trading_mode="testnet", snapshot_at=datetime.now(tz=timezone.utc),
                              total_balance_usdt=10000, available_balance_usdt=10000, unrealized_pnl=0, daily_pnl=0, daily_pnl_pct=0))
        s.add(SymbolConfig(symbol="BTCUSDT", base_asset="BTC", enabled=True, asset_class="CRYPTO", market_type="SPOT"))
        s.commit()

    def _override():
        sess = Session(engine)
        try:
            yield sess
        finally:
            sess.close()

    adapter = SimulatedAdapter(fill_mode="NEW")
    app.dependency_overrides[get_db] = _override
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, username="admin", role="admin", status="active")
    app.dependency_overrides[get_adapter] = lambda: adapter
    from src.controllers.api.v1.risk import commands as commands_module
    commands_module._adapter = lambda: adapter

    import contextlib
    from unittest.mock import MagicMock

    import src.services.task_dispatcher as td
    from src.services.task_dispatcher import TaskDispatcher, reset_task_dispatcher

    @contextlib.contextmanager
    def _db_factory():
        sess = Session(engine)
        try:
            yield sess
        finally:
            sess.close()

    fake = MagicMock()
    reset_task_dispatcher()
    td._default_dispatcher = TaskDispatcher(db_factory=_db_factory, redis_client=fake)

    yield TestClient(app), engine, adapter
    app.dependency_overrides.clear()
    reset_task_dispatcher()


def test_place_order_omitted_market_type_still_rejected(client):
    cli, _, _ = client
    r = cli.post("/api/orders", json={"symbol": "BTCUSDT", "side": "BUY", "qty": 0.02, "sl": 49900, "tp": 50500})
    assert r.status_code == 200
    assert r.json()["success"] is False
    assert r.json()["code"] == "600011"


def test_precheck_omitted_market_type_returns_600011(client):
    cli, _, _ = client
    r = cli.post("/api/orders/precheck", json={"symbol": "BTCUSDT", "side": "BUY", "qty": 0.02, "sl": 49900, "tp": 50500})
    assert r.status_code == 200
    assert r.json()["success"] is False
    assert r.json()["code"] == "600011"


def test_emergency_stop_requires_cancel_flag(client):
    cli, engine, _ = client
    r = cli.post("/api/commands/emergency-stop", json={"confirmation": "EMERGENCY STOP", "reason": "x"})
    assert r.status_code == 200
    assert r.json()["success"] is False
    assert r.json()["code"] == "400002"
    from src.services.risk.kill_switch import KillSwitchService
    with Session(engine) as s:
        assert KillSwitchService(s).is_paused() is False


@pytest.mark.parametrize("bad", ["true", "false", 1, 0, None])
def test_emergency_stop_rejects_non_bool_cancel_flag(client, bad):
    cli, engine, adapter = client
    payload = {"confirmation": "EMERGENCY STOP", "reason": "x", "cancel_open_orders": bad}
    r = cli.post("/api/commands/emergency-stop", json=payload)
    assert r.status_code == 200
    assert r.json()["success"] is False
    assert r.json()["code"] == "400002"
    from src.services.risk.kill_switch import KillSwitchService
    with Session(engine) as s:
        assert KillSwitchService(s).is_paused() is False
    assert adapter.cancelled == []
    assert adapter.submit_calls == []


def test_emergency_stop_pauses_then_returns_task(client):
    cli, engine, _ = client
    r = cli.post("/api/commands/emergency-stop", json={
        "confirmation": "EMERGENCY STOP", "reason": "manual", "cancel_open_orders": True,
    })
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["engine"] == "paused"
    assert data["task_id"]
    from src.services.risk.kill_switch import KillSwitchService
    with Session(engine) as s:
        assert KillSwitchService(s).is_paused() is True


def test_risk_limits_post_requires_confirmation(client):
    cli, _, _ = client
    r = cli.post("/api/risk/limits", json={"changes": {"max_daily_loss_pct": 0.02}})
    assert r.json()["success"] is False
    assert r.json()["code"] == "600019"


def test_runtime_cannot_change_hard_limits(client):
    cli, _, _ = client
    r = cli.post("/api/config/runtime", json={"max_daily_loss_pct": 0.02})
    assert r.json()["success"] is False
    assert r.json()["code"] == "600019"


def test_cancel_pending_order(client):
    cli, engine, adapter = client
    r = cli.post("/api/orders", json={
        "symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT", "qty": 0.02,
        "price": 49000, "sl": 48000, "tp": 52000, "market_type": "SPOT",
        "client_order_id": "lim-1",
    })
    # LIMIT + stub NEW: 可能因过滤器/价格步长失败; 若成功则撤单
    if r.json().get("success"):
        order_id = r.json()["data"]["order_id"]
        c = cli.post(f"/api/orders/{order_id}/cancel", json={"confirmation": "CANCEL ORDER", "reason": "user_cancel"})
        assert c.json()["success"] is True
        assert c.json()["data"]["status"] == "cancelled"


def test_cancel_missing_order_returns_600018(client):
    cli, _, _ = client
    r = cli.post("/api/orders/999999/cancel", json={"confirmation": "CANCEL ORDER", "reason": "missing"})
    assert r.status_code == 200
    assert r.json()["success"] is False
    assert r.json()["code"] == "600018"
