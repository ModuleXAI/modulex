"""Database error classification that never relies on message text."""

from __future__ import annotations


def _error_chain(error: BaseException):
    current = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = getattr(current, "orig", None) or getattr(current, "__cause__", None)


def is_postgres_unique_constraint(error: BaseException, constraint_name: str) -> bool:
    """Match one exact PostgreSQL unique constraint by SQLSTATE and diagnostic name."""
    sqlstate = None
    violated = None
    for item in _error_chain(error):
        sqlstate = sqlstate or getattr(item, "sqlstate", None) or getattr(item, "pgcode", None)
        violated = violated or getattr(item, "constraint_name", None)
        diagnostic = getattr(item, "diag", None)
        violated = violated or getattr(diagnostic, "constraint_name", None)
    return sqlstate == "23505" and violated == constraint_name


def postgres_sqlstate(error: BaseException) -> str | None:
    """Return the first structured PostgreSQL SQLSTATE in an exception chain."""
    for item in _error_chain(error):
        value = getattr(item, "sqlstate", None) or getattr(item, "pgcode", None)
        if value:
            return str(value)
    return None
