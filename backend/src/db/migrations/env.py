import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# 将 src/ 加入路径，确保模型可导入
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.configs.app_configs import ensure_psycopg2_driver, get_settings

# 从 src.models 导入所有模型类，确保 Base.metadata 包含全部表（必须显式 import 触发注册）
from src.models import (  # noqa: F401
    Account,
    AccountSnapshot,
    AgentInvocation,
    AgentPendingAction,
    AIDecision,
    AuditLog,
    Base,
    Candle,
    DailyReport,
    DecisionReview,
    EventInbox,
    EventOutbox,
    ExperienceRecord,
    ExperienceSummary,
    ExperienceV2,
    FactorCandidate,
    FactorDefinition,
    FactorSnapshot,
    FundingPayment,
    IndicatorSnapshot,
    LabBacktestRun,
    LabCandidate,
    OnboardingState,
    OpsDiagnosis,
    Order,
    ParameterVersion,
    Position,
    PromptTemplate,
    ProposalDraft,
    ReconciliationItem,
    ReconciliationRun,
    RegimeSnapshot,
    RiskEvent,
    RiskProfile,
    ShadowDecision,
    ShadowEvaluation,
    StrategyScore,
    SymbolConfig,
    SystemSetting,
    TaskRequest,
    Trade,
    TradeAttribution,
    TradingAgent,
    TradingAgentDraft,
    TradingAgentMemory,
    TradingAgentMessage,
    TradingAgentProposal,
    TradingAgentSession,
    TradingAgentVersion,
    User,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_database_url() -> str:
    """优先使用 Alembic 显式传入的 URL；否则回退到应用配置。

    回退用 db_uri 而非 DATABASE_URL 裸字段：后者默认空串（.env 未显式设置时），
    db_uri 会按 PG_* 字段拼接——否则 upgrade-db 在这类机器上必炸。
    """
    configured_url = config.get_main_option("sqlalchemy.url")
    if configured_url and configured_url != "driver://user:pass@localhost/dbname":
        return ensure_psycopg2_driver(configured_url)
    return ensure_psycopg2_driver(get_settings().db_uri)


def run_migrations_offline() -> None:
    context.configure(
        url=_get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _get_database_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
