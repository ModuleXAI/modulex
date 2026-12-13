import logging
import secrets

from app.core.safe_logging import DiagnosticFormatter


def test_formatted_diagnostics_never_include_values_or_tracebacks():
    marker = secrets.token_hex(16)
    try:
        raise ValueError(marker)
    except ValueError as exc:
        record = logging.LogRecord(
            "app.api." + marker, logging.ERROR, marker, 42, marker + " %s",
            (marker,), (type(exc), exc, exc.__traceback__), sinfo=marker,
        )
    assert DiagnosticFormatter().format(record) == "ModuleX | ERROR | api | line 42"
