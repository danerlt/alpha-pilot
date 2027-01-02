import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy import create_engine, text

from scripts.upgrade_db import MIGRATION_ADVISORY_LOCK_KEY

BACKEND_ROOT = Path(__file__).resolve().parents[2]
ADMIN_URL = "postgresql+psycopg2://alphapilot:alphapilot@localhost:5442/alphapilot"
LOCK_DB_NAME = "alphapilot_migrate_lock"
LOCK_DB_URL = f"postgresql+psycopg2://alphapilot:alphapilot@localhost:5442/{LOCK_DB_NAME}"
LOCK_DB_DSN = f"dbname={LOCK_DB_NAME} user=alphapilot password=alphapilot host=localhost port=5442"


def _admin_engine():
    return create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")


def _recreate_empty_lock_db() -> None:
    engine = _admin_engine()
    with engine.connect() as conn:
        conn.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = :db_name AND pid <> pg_backend_pid()"
            ),
            {"db_name": LOCK_DB_NAME},
        )
        conn.execute(text(f'DROP DATABASE IF EXISTS "{LOCK_DB_NAME}"'))
        conn.execute(text(f'CREATE DATABASE "{LOCK_DB_NAME}"'))
    engine.dispose()


def _upgrade_env() -> dict[str, str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = LOCK_DB_URL
    env["ALPHAPILOT_SKIP_SECRET_VALIDATION"] = "1"
    env["PYTHONPATH"] = str(BACKEND_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _spawn_upgrade() -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "scripts/upgrade_db.py"],
        cwd=BACKEND_ROOT,
        env=_upgrade_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _alembic_current() -> str:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "src/db/alembic.ini", "current"],
        cwd=BACKEND_ROOT,
        env=_upgrade_env(),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout + result.stderr


def _assert_no_unique_violation(output: str) -> None:
    lowered = output.lower()
    assert "uniqueviolation" not in lowered
    assert "funding_payments_id_seq" not in output or "already exists" not in lowered
    assert "alembic_version" not in lowered or "duplicate" not in lowered


def test_concurrent_upgrade_db_on_empty_database_both_succeed():
    _recreate_empty_lock_db()
    first = _spawn_upgrade()
    second = _spawn_upgrade()
    first_out, _ = first.communicate(timeout=180)
    second_out, _ = second.communicate(timeout=180)

    assert first.returncode == 0, first_out
    assert second.returncode == 0, second_out
    _assert_no_unique_violation(first_out)
    _assert_no_unique_violation(second_out)
    current = _alembic_current()
    assert "(head)" in current

    engine = create_engine(LOCK_DB_URL)
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
    engine.dispose()
    assert len(rows) == 1


def test_upgrade_db_waits_for_external_advisory_lock_then_succeeds():
    _recreate_empty_lock_db()
    holder = psycopg2.connect(LOCK_DB_DSN)
    holder.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    cursor = holder.cursor()
    cursor.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_ADVISORY_LOCK_KEY,))

    proc = _spawn_upgrade()
    try:
        deadline = time.time() + 15
        blocked = False
        while time.time() < deadline:
            if proc.poll() is not None:
                output, _ = proc.communicate(timeout=5)
                raise AssertionError(f"upgrade_db.py 在外部持锁期间提前退出: code={proc.returncode}\n{output}")
            engine = create_engine(LOCK_DB_URL, isolation_level="AUTOCOMMIT")
            with engine.connect() as conn:
                waiting = conn.execute(
                    text(
                        "SELECT state, query FROM pg_stat_activity "
                        "WHERE datname = :db_name AND pid <> pg_backend_pid() "
                        "AND query ILIKE '%pg_advisory_lock%'"
                    ),
                    {"db_name": LOCK_DB_NAME},
                ).fetchall()
                idle_in_tx = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM pg_stat_activity "
                        "WHERE datname = :db_name AND pid <> pg_backend_pid() "
                        "AND state = 'idle in transaction'"
                    ),
                    {"db_name": LOCK_DB_NAME},
                ).scalar()
            engine.dispose()
            assert idle_in_tx == 0
            if waiting:
                blocked = True
                break
            time.sleep(0.2)
        assert blocked, "upgrade_db.py 未在外部 advisory lock 上等待"
        assert proc.poll() is None
    finally:
        cursor.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_ADVISORY_LOCK_KEY,))
        cursor.close()
        holder.close()

    output, _ = proc.communicate(timeout=180)
    assert proc.returncode == 0, output
    _assert_no_unique_violation(output)
    current = _alembic_current()
    assert "(head)" in current
