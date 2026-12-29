"""FastAPI 应用入口 — ``src/app.py``（模板规范的"src 内唯一启动文件"）。

``from src.app import app`` 即可获取 FastAPI 实例。
原 ``src/app/`` 包改名为 ``src/api/``，避免与本文件命名冲突。

阶段 1 内容：
- 中间件栈注入（CorrelationId / RequestLogging / ErrorLogging）
- 注册全局 exception handler（兼容现有 HTTPException 行为）
- 复用现有 routers (``src/api/routers/*``) 与 lifespan、admin_bootstrap
- 响应体格式 / 异常处理保持当前行为（不切 Response[T]）

阶段 4 / 5 会再次重构（路由迁到 controllers/、移除 lifespan 内 scheduler）。
"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from asgi_correlation_id import CorrelationIdMiddleware
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.common.exception.exception_handler import register_exception_handlers
from src.configs import get_app_config
from src.controllers.api.v1.risk.commands import router as _commands_router
from src.controllers.api.v1.system.events_catchup import router as _events_catchup_router
from src.controllers.router import router as _root_router
from src.controllers.websocket import redis_subscriber, websocket_endpoint
from src.controllers.websocket_market import market_websocket_endpoint
from src.db.session import get_db_session
from src.middleware.error_logging_middleware import ErrorLoggingMiddleware
from src.middleware.request_logging_middleware import RequestLoggingMiddleware
from src.services.admin_bootstrap import (
    ensure_default_admin,
    ensure_default_prompt_template,
    ensure_default_risk_profile,
    ensure_default_symbol_configs,
)
from src.utils.log import init_logger
from src.utils.uuid import get_uuid_without_hyphen

# 初始化日志（必须在最早）
init_logger("api")

logger = logging.getLogger("app")

_scheduler: BackgroundScheduler | None = None


async def _periodic_heartbeat_check(interval_seconds: float = 5.0) -> None:
    """API 进程周期检查调度心跳并落库告警, 不依赖页面或心跳接口被调用。"""
    from src.services.system.engine_heartbeat import check_and_alert

    loop = asyncio.get_event_loop()

    def _run() -> None:
        with get_db_session() as db:
            check_and_alert(db)
            db.commit()

    while True:
        try:
            await loop.run_in_executor(None, _run)
        except Exception:  # noqa: BLE001
            logger.warning("periodic heartbeat check failed (non-fatal)", exc_info=True)
        await asyncio.sleep(interval_seconds)


async def _periodic_config_refresh(interval_seconds: float) -> None:
    """API 进程后台任务：每 interval_seconds 从 DB 兜底刷新 runtime 配置（ADR-0001 P1）。

    每个 uvicorn worker 各跑一份，保证多 worker 都能感知前端设置页的配置变更；
    刷新是同步 DB I/O，丢线程池执行避免阻塞事件循环。
    """
    from src.services.system.runtime_config import refresh_runtime_settings_safe

    loop = asyncio.get_event_loop()
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await loop.run_in_executor(
                None, lambda: refresh_runtime_settings_safe(source="api_periodic")
            )
        except Exception:  # noqa: BLE001
            logger.warning("periodic config refresh failed (non-fatal)", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """API 进程 lifespan。

    Stage 5 后：scheduler 由独立 ``scripts/start_scheduler.py`` 进程跑（单容器）；
    本 lifespan **不再启动 APScheduler**，仅做 admin bootstrap + Redis Pub/Sub 订阅。

    向后兼容：如果环境变量 ``ALPHAPILOT_API_EMBED_SCHEDULER=1``（默认 0），
    api 进程仍内嵌 scheduler（开发 / 单进程调试用）。
    """
    global _scheduler
    settings = get_app_config()

    with get_db_session() as db:
        ensure_default_admin(db, settings)
        # 开箱确保有 active risk_profile,否则策略调度链每轮 skipped 永不交易
        ensure_default_risk_profile(db, settings)
        # 开箱 seed 交易对,否则自选列表空/价格 $0.000/ws-market 4404
        ensure_default_symbol_configs(db, settings)
        # 开箱 seed AI 决策 prompt,否则决策链 PromptTemplateNotFound→静默 HOLD 不落库→AI 决策页空
        ensure_default_prompt_template(db, settings)

    # DB runtime 配置加载 (前端设置页写入的交易所/LLM/风控配置; env 只做 fallback)
    from src.services.system.runtime_config import refresh_runtime_settings_safe

    refresh_runtime_settings_safe(source="api_startup")

    from src.services.system.engine_heartbeat import ensure_grace

    with get_db_session() as db:
        mode = get_app_config().TRADING_MODE
        ensure_grace(db, trading_mode=mode.value if hasattr(mode, "value") else str(mode))
        db.commit()

    embed_scheduler = os.getenv("ALPHAPILOT_API_EMBED_SCHEDULER", "0") == "1"
    if embed_scheduler:
        _scheduler = BackgroundScheduler()
        from src.workers.scheduler_jobs import (
            new_position_monitor_job,
            new_strategy_pipeline_job,
        )
        _scheduler.add_job(
            new_strategy_pipeline_job, "interval",
            minutes=settings.STRATEGY_LOOP_INTERVAL_MINUTES, id="strategy_loop",
        )
        _scheduler.add_job(
            new_position_monitor_job, "interval",
            seconds=settings.POSITION_MONITOR_INTERVAL_SECONDS, id="position_monitor",
        )
        logger.info("API embedded scheduler using V1 pipeline worker")
        _scheduler.start()
        logger.info(
            "interval: strategy_loop=%dm, position_monitor=%ds",
            settings.STRATEGY_LOOP_INTERVAL_MINUTES,
            settings.POSITION_MONITOR_INTERVAL_SECONDS,
        )
    else:
        logger.info("API process: scheduler not embedded (run scripts/start_scheduler.py separately)")

    ws_task = asyncio.create_task(redis_subscriber(settings.REDIS_URL))
    logger.info("Redis subscriber task started")

    heartbeat_task = asyncio.create_task(_periodic_heartbeat_check(5.0))
    logger.info("Periodic heartbeat check task started (interval=5s)")

    config_refresh_task = asyncio.create_task(
        _periodic_config_refresh(settings.CONFIG_REFRESH_INTERVAL_SECONDS)
    )
    logger.info(
        "Periodic config refresh task started (interval=%ds)",
        settings.CONFIG_REFRESH_INTERVAL_SECONDS,
    )

    # ADR-0001 P2: 订阅 config 广播，前端改配置毫秒级下发到本 worker
    from src.services.system.config_pubsub import config_subscriber_task

    config_sub_task = asyncio.create_task(config_subscriber_task(settings.REDIS_URL))
    logger.info("Config subscriber task started")

    yield

    for _task in (ws_task, heartbeat_task, config_refresh_task, config_sub_task):
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


def _docs_enabled() -> bool:
    """testnet 默认开 docs，mainnet 默认关。可被 ALPHAPILOT_FORCE_DOCS=1 强开。"""
    if os.getenv("ALPHAPILOT_FORCE_DOCS") == "1":
        return True
    settings = get_app_config()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    return mode != "mainnet"


def create_app() -> FastAPI:
    settings = get_app_config()
    docs_on = _docs_enabled()

    app = FastAPI(
        title="AlphaPilot API",
        description="AI Autonomous Trading System",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if docs_on else None,
        redoc_url="/redoc" if docs_on else None,
        openapi_url="/openapi.json" if docs_on else None,
    )

    # ── 全局 exception handler（注册以便阶段 4 切 Response[T] 时直接生效）─
    register_exception_handlers(app)

    # ── 中间件（注册顺序从内到外）────────────────────────────────────────
    app.add_middleware(ErrorLoggingMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    if settings.ENABLE_CORS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.CORS_ALLOWED_ORIGINS,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=settings.CORS_EXPOSE_HEADERS,
        )
    app.add_middleware(
        CorrelationIdMiddleware,
        header_name="X-Request-ID",
        generator=get_uuid_without_hyphen,
        update_request_header=True,
    )

    # ── 路由（沿用现有 routers，阶段 4 重组到 controllers/）────────────────
    app.include_router(_root_router)
    app.include_router(_commands_router)
    app.include_router(_events_catchup_router)
    app.add_api_websocket_route("/ws", websocket_endpoint)
    app.add_api_websocket_route("/ws/market", market_websocket_endpoint)

    _use_route_names_as_operation_ids(app)

    return app


def _use_route_names_as_operation_ids(app: FastAPI) -> None:
    """operation_id 缺省取 endpoint 函数名 (webapp 架构 B1)。

    FastAPI 默认生成 `<name>_<path>_<method>` 一类又长又随路径变的 id,
    前端 openapi-typescript 生成的函数名会跟着漂移。函数名唯一性由
    tests/api/test_openapi_contract.py 守护; 同函数挂多路径时在路由装饰器
    显式给 operation_id。
    """
    from fastapi.routing import APIRoute

    for route in app.routes:
        if isinstance(route, APIRoute) and route.operation_id is None:
            route.operation_id = route.name


app = create_app()


__all__ = ["app", "create_app", "lifespan"]
