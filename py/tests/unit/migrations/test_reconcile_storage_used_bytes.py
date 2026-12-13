"""The boot reconciler must agree with the RUNTIME accounting rule.

Invariant 4 of the Files service: a soft delete stamps ``deleted_at`` and nothing else — the object
is still stored, still billed, and its bytes are never credited back. The reconciler recomputes the
same counter from the source tables on every boot, so if it summed only live rows it would silently
refund every trashed byte on the next deploy, and deleting to trash would buy free quota against
storage nobody actually released. Measured on staging before the fix: 265,142 B across 21 rows.

Asserted against the SQL text because the statement is what ships; a green run of the module against
an empty database would prove nothing about which rows it counts.
"""
from __future__ import annotations

import re

from migrations.schema.reconcile_storage_used_bytes import (
    RECONCILE_KB_ONLY_SQL,
    RECONCILE_WITH_FILES_SQL,
)


def _files_subquery(sql: str) -> str:
    """The SUM over organization_files, without the kb_documents one."""
    match = re.search(r"SELECT SUM\(f\.size\).*?\)", sql, re.S)
    assert match, sql
    return match.group(0)


def test_the_files_sum_counts_soft_deleted_rows():
    """A trashed file keeps occupying storage, so it keeps occupying quota until it is really gone."""
    assert "deleted_at" not in _files_subquery(RECONCILE_WITH_FILES_SQL), (
        "filtering on deleted_at makes every deploy refund trashed bytes"
    )


def test_the_files_sum_is_still_scoped_to_the_organization():
    """Dropping the deleted_at predicate must not have loosened the tenancy predicate with it."""
    assert "f.organization_id = o.id" in _files_subquery(RECONCILE_WITH_FILES_SQL)


def test_both_sources_are_still_summed():
    """The counter backs BOTH products; losing either term silently under-reports the org."""
    assert "kb_documents" in RECONCILE_WITH_FILES_SQL
    assert "organization_files" in RECONCILE_WITH_FILES_SQL


def test_the_fallback_still_covers_the_case_where_files_tables_are_absent():
    assert "organization_files" not in RECONCILE_KB_ONLY_SQL
    assert "kb_documents" in RECONCILE_KB_ONLY_SQL


def test_it_recomputes_rather_than_accumulating():
    """Idempotence is what lets this run on every boot; '+=' would inflate the counter each time."""
    for sql in (RECONCILE_WITH_FILES_SQL, RECONCILE_KB_ONLY_SQL):
        assert "storage_used_bytes =" in sql
        assert "storage_used_bytes +" not in sql
