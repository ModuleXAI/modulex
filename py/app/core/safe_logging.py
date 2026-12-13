"""Allowlisted, content-free diagnostics for the API and background workers."""
from __future__ import annotations

import logging
import sys

# No logger names, user-controlled values, arguments, tracebacks, headers or URLs.
# The source line is useful with a pinned revision. Only fixed categories are emitted.
_COMPONENTS = {
    "app.api": "api", "app.services": "service", "app.workers": "worker",
    "app.core": "core", "uvicorn": "http", "procrastinate": "queue",
    "sqlalchemy": "database", "migrations": "schema",
}


class DiagnosticFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        level = "ERROR" if record.levelno >= logging.ERROR else "WARNING"
        component = next((label for prefix, label in _COMPONENTS.items()
                          if record.name == prefix or record.name.startswith(prefix + ".")), "runtime")
        line = record.lineno if type(record.lineno) is int else 0
        return f"ModuleX | {level} | {component} | line {line}"


def configure_logging() -> None:
    """Run in a service process before it accepts traffic."""
    logging.raiseExceptions = False
    logging.captureWarnings(True)
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(logging.WARNING)
    handler.setFormatter(DiagnosticFormatter())
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)
    for logger in list(logging.Logger.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            logger.handlers.clear()
            logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
