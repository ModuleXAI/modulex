"""Check the workspace lock query without a database."""
from app.core.concurrency import ORG_ADVISORY_LOCK_SQL


def test_advisory_lock_sql_uses_pg_advisory_xact_lock_hashtext():
    assert "pg_advisory_xact_lock(hashtext(" in ORG_ADVISORY_LOCK_SQL
    assert ":org_id" in ORG_ADVISORY_LOCK_SQL
