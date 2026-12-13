"""Metadata/shape tests for the Organization Files product schema (Phase 2, sub-phase 2a).

DB-free: asserts the ORM models register the expected tables, the load-bearing partial-unique index,
the context check-constraint, and the storage counter column — plus the migration's SQL shape. The
accounting behavior (register/quota/soft-delete) is covered by service tests in later sub-phases.
"""
from __future__ import annotations

import app.models  # noqa: F401  — registers all models on Base.metadata
from app.core.database import Base
from app.models.organization import Organization


def _table(name: str):
    assert name in Base.metadata.tables, f"table {name} not registered"
    return Base.metadata.tables[name]


def test_files_tables_registered():
    _table("organization_files")
    _table("organization_file_folders")


def test_active_key_partial_unique_index():
    files = _table("organization_files")
    idx = {i.name: i for i in files.indexes}
    uq = idx.get("uq_org_files_key_active")
    assert uq is not None and uq.unique, "active-key unique index missing or not unique"
    # Must be a PARTIAL index (WHERE deleted_at IS NULL) so soft-deleted rows don't block re-register.
    assert uq.dialect_options["postgresql"].get("where") is not None


def test_context_check_constraint_present():
    files = _table("organization_files")
    names = {c.name for c in files.constraints if c.name}
    assert "chk_org_file_context" in names


def test_no_duplicate_column_indexes():
    # index=True on FK columns was dropped in favor of explicitly-named indexes; guard against the
    # auto ix_* duplicates creeping back.
    files = _table("organization_files")
    names = {i.name for i in files.indexes}
    assert "ix_organization_files_organization_id" not in names
    assert "ix_organization_files_folder_id" not in names
    assert "idx_org_files_org" in names and "idx_org_files_folder" in names


def test_timestamp_columns_are_timezone_aware():
    """TIMESTAMPTZ is load-bearing: the Phase-7 retention sweep compares deleted_at against a
    tz-aware cutoff, and a naive column raises 'can't compare offset-naive and offset-aware'."""
    for table, columns in (
        ("organization_files", ("deleted_at", "uploaded_at", "updated_at")),
        ("organization_file_folders", ("deleted_at", "created_at", "updated_at")),
    ):
        cols = _table(table).columns
        for name in columns:
            assert cols[name].type.timezone is True, f"{table}.{name} must be TIMESTAMPTZ"


def test_storage_counter_column():
    col = Organization.__table__.columns.get("storage_used_bytes")
    assert col is not None, "organizations.storage_used_bytes missing"
    assert col.nullable is False
    assert col.server_default is not None  # server_default="0" so existing rows backfill to 0


def test_migration_sql_shape():
    from migrations.schema.add_organization_files import (
        ADD_COUNTER_SQL, FILE_NAME_UNIQUE_SQL, FOLDER_NAME_UNIQUE_SQL,
    )

    assert "ADD COLUMN IF NOT EXISTS storage_used_bytes BIGINT NOT NULL DEFAULT 0" in ADD_COUNTER_SQL
    # Expression partial-unique indexes coalesce over the nullable folder/parent + are partial.
    assert "coalesce(folder_id::text, '')" in FILE_NAME_UNIQUE_SQL
    assert "WHERE deleted_at IS NULL AND context = 'files'" in FILE_NAME_UNIQUE_SQL
    assert "coalesce(parent_id::text, '')" in FOLDER_NAME_UNIQUE_SQL
    assert "CREATE UNIQUE INDEX IF NOT EXISTS" in FILE_NAME_UNIQUE_SQL
