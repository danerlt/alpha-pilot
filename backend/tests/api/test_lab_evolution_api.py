"""Contract v1 API: rollback slot, whitelist, new lab endpoints."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.app import app
from src.controllers.dependencies import get_current_user
from src.db.session import get_db
from src.models import Base
from src.models.trade import Trade


@pytest.fixture
def engine():
    eng = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(eng)
    now = datetime.now(tz=timezone.utc)
    with Session(eng) as s:
        for i in range(30):
            s.add(Trade(
                account_id=1, trading_mode="testnet", position_id=i + 1,
                symbol="BTCUSDT", side="LONG", quantity=0.01,
                entry_price=100.0, exit_price=101.0, pnl=1.0, pnl_pct=0.01,
                exit_reason="take_profit", opened_at=now - timedelta(hours=2),
                closed_at=now - timedelta(days=20, minutes=i), holding_seconds=7200,
                market_type="SPOT", asset_class="CRYPTO", position_side="LONG",
            ))
        s.commit()
    return eng


def _client(engine, role: str) -> TestClient:
    def _override():
        s = Session(engine)
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, username="u", role=role, status="active",
    )
    return TestClient(app)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    app.dependency_overrides.clear()


def test_submit_rejects_non_whitelist(engine):
    trader = _client(engine, "trader")
    r = trader.post("/api/lab/candidates", json={
        "name": "bad-risk", "params": {"max_daily_loss_pct": 0.9},
    })
    body = r.json()
    assert r.status_code == 200
    assert body["success"] is False
    assert body["code"] == "400002"
    assert body["details"]["reason_code"] == "params_not_whitelisted"


def test_rollback_omitting_slot_rejected(engine):
    admin = _client(engine, "admin")
    r = admin.post("/api/lab/versions/rollback", json={"reason": "need slot"})
    body = r.json()
    assert r.status_code == 200
    assert body["success"] is False
    assert body["code"] == "400002"
    assert body["details"]["reason_code"] == "rollback_slot_required"


def test_new_read_endpoints(engine):
    viewer = _client(engine, "viewer")
    assert viewer.get("/api/lab/learning-records").json()["success"] is True
    active = viewer.get("/api/lab/versions/active").json()
    assert active["success"] is True
    assert active["data"]["live"] is None
    assert active["data"]["canary"] is None
    status = viewer.get("/api/lab/evolution/status").json()
    assert status["success"] is True
    assert status["data"]["state"] in {"running", "paused"}
    assert viewer.get("/api/lab/versions").json()["success"] is True
