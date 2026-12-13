"""Storage limits for a project's external end-users.

Two ceilings, both optional and both set by the organization's admin — at
creation and afterwards — because only they know what their end-users are for.

* ``per_user_limit_bytes`` — how much ONE external end-user may store. This is
  the ceiling that has a real default, because it guards the risk the feature
  introduces: without it a single end-user can consume everything the
  organization has, and the organization has no relationship with that person
  beyond a JWT.
* ``project_limit_bytes`` — how much the project's end-users may store between
  them. Defaults to *no additional ceiling*: the organization's own storage
  quota already bounds it, and inventing a second smaller number would confront
  an admin with a limit they never set. It exists for ring-fencing one project
  away from the rest of the organization's allowance.

Usage counts LIVE bytes only, so deleting a file frees the space. That is what
a quota means to the person hitting it, and it is deliberately different from
the organization-level counter, which has a known reconciliation quirk around
soft-deleted bytes.
"""

from __future__ import annotations

from typing import Any, Optional

# 25 MiB. Generous for the documents an assistant writes on someone's behalf,
# small enough that one abusive end-user cannot exhaust an organization's plan.
DEFAULT_PER_USER_LIMIT_BYTES = 25 * 1024 * 1024

_SETTINGS_KEY = "storage"
_PROJECT_KEY = "project_limit_bytes"
_PER_USER_KEY = "per_user_limit_bytes"


class ProjectStorageSettingsError(ValueError):
    """The storage block on a project's settings cannot be used."""


def _read_limit(block: dict, key: str) -> Optional[int]:
    if key not in block:
        return None
    value = block[key]
    if value is None:
        return None
    # bool is an int subclass, and `True` would silently become a 1-byte quota.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProjectStorageSettingsError(
            f"settings.storage.{key} must be a whole number of bytes, or null for no limit"
        )
    if value <= 0:
        raise ProjectStorageSettingsError(
            f"settings.storage.{key} must be greater than zero; use null to remove the limit"
        )
    return value


def validate_storage_settings(settings: Optional[dict[str, Any]]) -> None:
    """Reject a storage block the runtime would later have to guess about."""
    if not settings:
        return
    block = settings.get(_SETTINGS_KEY)
    if block is None:
        return
    if not isinstance(block, dict):
        raise ProjectStorageSettingsError("settings.storage must be an object")

    unknown = sorted(set(block) - {_PROJECT_KEY, _PER_USER_KEY})
    if unknown:
        # A typo here is a limit that silently does not exist, which is the
        # failure mode we keep meeting: configured-looking and unenforced.
        raise ProjectStorageSettingsError(
            f"settings.storage has unknown keys {unknown}; expected "
            f"{_PROJECT_KEY} and/or {_PER_USER_KEY}"
        )

    project_limit = _read_limit(block, _PROJECT_KEY)
    per_user_limit = _read_limit(block, _PER_USER_KEY)
    if project_limit is not None and per_user_limit is not None:
        if per_user_limit > project_limit:
            raise ProjectStorageSettingsError(
                "settings.storage.per_user_limit_bytes is larger than "
                "project_limit_bytes, so it can never be reached. Lower it, or raise "
                "the project limit."
            )


def storage_limits(settings: Optional[dict[str, Any]]) -> tuple[Optional[int], int]:
    """``(project_limit_bytes | None, per_user_limit_bytes)`` for a project.

    Reads the same validated shape the admin saved. An absent per-user limit
    falls back to the default rather than to "unlimited": the whole point of
    that ceiling is that it applies to someone the organization never vetted.
    """
    block = (settings or {}).get(_SETTINGS_KEY)
    if not isinstance(block, dict):
        return None, DEFAULT_PER_USER_LIMIT_BYTES

    project_limit = _read_limit(block, _PROJECT_KEY)
    per_user_limit = _read_limit(block, _PER_USER_KEY)
    return project_limit, (
        per_user_limit if per_user_limit is not None else DEFAULT_PER_USER_LIMIT_BYTES
    )
