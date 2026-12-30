"""迁移/引擎 URL 必须落到已安装的 psycopg2，避免 SQLAlchemy 2.1 默认去 import psycopg。"""

from sqlalchemy import create_engine
from sqlalchemy.engine.url import make_url

from src.configs.app_configs import AppConfig, ensure_psycopg2_driver


def test_ensure_psycopg2_driver_rewrites_driverless_postgresql_url():
    url = "postgresql://alphapilot:secret@ap-postgres:5432/alphapilot_dev"
    rewritten = ensure_psycopg2_driver(url)
    assert rewritten == "postgresql+psycopg2://alphapilot:secret@ap-postgres:5432/alphapilot_dev"
    assert make_url(rewritten).drivername == "postgresql+psycopg2"


def test_ensure_psycopg2_driver_rewrites_postgres_scheme():
    url = "postgres://alphapilot:secret@localhost:5442/alphapilot"
    assert (
        ensure_psycopg2_driver(url)
        == "postgresql+psycopg2://alphapilot:secret@localhost:5442/alphapilot"
    )


def test_ensure_psycopg2_driver_keeps_explicit_psycopg2_url():
    url = "postgresql+psycopg2://alphapilot:secret@localhost:5442/alphapilot"
    assert ensure_psycopg2_driver(url) == url


def test_ensure_psycopg2_driver_preserves_query_string():
    url = "postgresql://alphapilot:secret@localhost:5442/alphapilot?sslmode=require"
    rewritten = ensure_psycopg2_driver(url)
    assert (
        rewritten
        == "postgresql+psycopg2://alphapilot:secret@localhost:5442/alphapilot?sslmode=require"
    )


def test_db_uri_compose_style_database_url_uses_psycopg2():
    settings = AppConfig(
        BINANCE_API_KEY="key",
        BINANCE_API_SECRET="secret",
        LLM_API_KEY="llmkey",
        DATABASE_URL="postgresql://alphapilot:alphapilot@ap-postgres:5432/alphapilot_dev",
        REDIS_URL="redis://localhost:6379/0",
    )
    assert settings.db_uri.startswith("postgresql+psycopg2://")
    assert make_url(settings.db_uri).drivername == "postgresql+psycopg2"


def test_db_uri_pg_fields_still_use_psycopg2():
    settings = AppConfig(
        BINANCE_API_KEY="key",
        BINANCE_API_SECRET="secret",
        LLM_API_KEY="llmkey",
        DATABASE_URL="",
        REDIS_URL="redis://localhost:6379/0",
        PG_USER="alphapilot",
        PG_PASSWORD="alphapilot",
        PG_HOST="localhost",
        PG_PORT=5442,
        PG_DB="alphapilot",
    )
    assert settings.db_uri.startswith("postgresql+psycopg2://")


def test_create_engine_with_rewritten_url_loads_psycopg2_not_psycopg():
    engine = create_engine(
        ensure_psycopg2_driver("postgresql://alphapilot:alphapilot@localhost:5442/alphapilot")
    )
    try:
        assert engine.dialect.driver == "psycopg2"
        assert engine.dialect.name == "postgresql"
    finally:
        engine.dispose()
