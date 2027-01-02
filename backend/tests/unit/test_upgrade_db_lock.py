from scripts.upgrade_db import MIGRATION_ADVISORY_LOCK_KEY, uses_postgres_advisory_lock


def test_migration_advisory_lock_key_is_signed_64bit():
    assert isinstance(MIGRATION_ADVISORY_LOCK_KEY, int)
    assert -(2**63) <= MIGRATION_ADVISORY_LOCK_KEY <= (2**63 - 1)


def test_advisory_lock_enabled_only_for_postgresql():
    assert uses_postgres_advisory_lock("postgresql+psycopg2://alphapilot:alphapilot@localhost:5442/alphapilot") is True
    assert uses_postgres_advisory_lock("postgresql://alphapilot:alphapilot@localhost:5442/alphapilot") is True
    assert uses_postgres_advisory_lock("sqlite:///tmp/alphapilot-migrate.db") is False
