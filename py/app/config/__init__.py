"""
Configuration utilities for environment-specific settings.
"""
import functools
import json
import os
from pathlib import Path
from typing import Optional

_ENVIRONMENT_ALIASES = {
    "prod": "production",
    "stage": "staging",
}


def normalize_environment(value: Optional[str] = None) -> str:
    """
    Normalize an environment name to its canonical form.

    Accepts either an explicit value or reads from the ENVIRONMENT env var.
    Aliases like "prod" -> "production" and "stage" -> "staging" are resolved
    so callers can rely on canonical strings ("production", "staging",
    "development", "local", ...) regardless of how the deployment was tagged.

    Args:
        value: Optional raw value. If None, reads ENVIRONMENT from the
               environment, defaulting to "development".

    Returns:
        Canonical, lowercased environment name.
    """
    raw = value if value is not None else os.getenv("ENVIRONMENT", "development")
    raw = (raw or "development").lower()
    return _ENVIRONMENT_ALIASES.get(raw, raw)
