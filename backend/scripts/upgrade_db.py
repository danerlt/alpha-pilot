"""运行所有待执行的 Alembic 迁移。"""
import os
import subprocess
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

from src.configs.app_configs import get_settings  # noqa: E402

# 固定 64 位锁 key，避免与其他业务 advisory lock 冲突。取值落在 PostgreSQL signed bigint 范围内。
MIGRATION_ADVISORY_LOCK_KEY = 0x41504D4947520001


def uses_postgres_advisory_lock(db_uri: str) -> bool:
    """仅 PostgreSQL 启用 advisory lock；SQLite 等其他后端直接跳过。"""
    return make_url(db_uri).get_backend_name() == "postgresql"


def _run_alembic_upgrade() -> None:
    print("Running pending migrations...", flush=True)
    # alembic 是 console_script，不会像 uvicorn 那样自动把 cwd 加入 sys.path，
    # 否则 env.py 的 `from src...` 会 ModuleNotFoundError。显式注入 PYTHONPATH=ROOT。
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    subprocess.run(
        ["alembic", "-c", "src/db/alembic.ini", "upgrade", "head"],
        check=True,
        env=env,
    )
    print("Migrations complete.", flush=True)


def _run_with_postgres_lock(db_uri: str) -> None:
    # AUTOCOMMIT：持锁连接不得开启长事务，否则 IDLE in transaction 会阻塞 Alembic DDL。
    lock_engine = create_engine(db_uri, isolation_level="AUTOCOMMIT")
    lock_conn = lock_engine.connect()
    try:
        print(f"Waiting for PostgreSQL advisory lock key={MIGRATION_ADVISORY_LOCK_KEY} ...", flush=True)
        lock_conn.execute(text("SELECT pg_advisory_lock(:lock_key)"), {"lock_key": MIGRATION_ADVISORY_LOCK_KEY})
        print(f"Acquired PostgreSQL advisory lock key={MIGRATION_ADVISORY_LOCK_KEY}.", flush=True)
        try:
            _run_alembic_upgrade()
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:lock_key)"), {"lock_key": MIGRATION_ADVISORY_LOCK_KEY})
            print(f"Released PostgreSQL advisory lock key={MIGRATION_ADVISORY_LOCK_KEY}.", flush=True)
    finally:
        lock_conn.close()
        lock_engine.dispose()


def main():
    db_uri = get_settings().db_uri
    if uses_postgres_advisory_lock(db_uri):
        _run_with_postgres_lock(db_uri)
        return
    print("Skipping PostgreSQL advisory lock: database backend is not PostgreSQL.", flush=True)
    _run_alembic_upgrade()


if __name__ == "__main__":
    main()
