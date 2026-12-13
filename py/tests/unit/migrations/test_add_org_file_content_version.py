from pathlib import Path


def test_file_content_version_migration_is_additive_and_registered() -> None:
    from migrations.schema.add_org_file_content_version import MIGRATION_SQL

    sql = "\n".join(MIGRATION_SQL)
    assert "ADD COLUMN IF NOT EXISTS content_version" in sql
    assert "content_version >= 1" in sql
    assert "NOT VALID" in sql
    assert "VALIDATE CONSTRAINT" in sql
    assert "add_org_file_content_version" in Path("app/api/system.py").read_text()
