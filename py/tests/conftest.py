"""Top-level test configuration.

Pytest auto-imports this file before any test module is collected.
We use it to populate environment variables that ``app.core.config.Settings``
reads at class-definition time — once the Settings class evaluates with an
empty ``DATABASE_URL`` it stays empty for the rest of the process, breaking
any later test that pulls in ``app.core.database``.

Real CI / local runs should override these via ``.env`` or exported vars;
the defaults here only need to keep imports healthy.
"""
import os

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://test:test@localhost:5432/test",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379")
os.environ.setdefault("ENCRYPTION_KEY", "x" * 64)
os.environ.setdefault("API_KEY_PEPPER", "y" * 64)
os.environ.setdefault("ENVIRONMENT", "test")
