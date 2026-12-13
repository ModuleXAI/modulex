"""Evaluate local resource limits. None is unlimited, zero blocks use, and missing keys are unmetered."""
from __future__ import annotations

from typing import Any, Mapping, Optional

# Sentinel for "absent key" so callers can tell "stored value was None (unlimited)"
# apart from "key not present (not metered)" even when default is None.
_MISSING = object()

# The three limit states (item 33/58).
UNLIMITED = "unlimited"
BLOCKED = "blocked"
METERED = "metered"
NOT_METERED = "not_metered"


def resolve_entitlement(
    entitlements: Optional[Mapping[str, Any]],
    key: str,
    default: Any = None,
) -> Any:
    """Read an entitlement value by key (supports dotted paths, e.g. ``quota.seats``).

    Returns the RAW stored value — which may legitimately be ``None`` (unlimited) or
    ``0`` (block); both are preserved. Returns ``default`` only when the key (or any
    segment of a dotted path) is ABSENT. ``resolve_entitlement({}, "x")`` -> ``default``.
    """
    if not entitlements:
        return default
    node: Any = entitlements
    for segment in key.split("."):
        if isinstance(node, Mapping) and segment in node:
            node = node[segment]
        else:
            return default
    return node


def is_unlimited(value: Any) -> bool:
    """True iff ``value`` is the unlimited sentinel (``None``). UNLIMITED -> skip check."""
    return value is None


def is_blocked(value: Any) -> bool:
    """True iff ``value`` is an explicit numeric ``0`` (BLOCK).

    Guards against ``bool`` (a feature flag ``False`` is NOT a numeric block) so only
    a real ``0``/``0.0`` quota counts as a block.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0


def interpret_limit(
    entitlements: Optional[Mapping[str, Any]],
    key: str,
) -> str:
    """Classify a limit key into one of UNLIMITED / BLOCKED / METERED / NOT_METERED.

    A single call-site convenience so gates don't re-implement the null/0/absent
    branching. ``NOT_METERED`` (absent) is distinct from ``UNLIMITED`` (present-but-null).
    """
    value = resolve_entitlement(entitlements, key, default=_MISSING)
    if value is _MISSING:
        return NOT_METERED
    if value is None:
        return UNLIMITED
    if is_blocked(value):
        return BLOCKED
    return METERED


def merge_overrides(
    base: Optional[Mapping[str, Any]],
    override: Optional[Mapping[str, Any]],
) -> dict:
    """Deep-merge ``override`` over ``base`` (for the per-org ENTERPRISE layer, item 58).

    Override wins per key. Nested dicts merge recursively; any other value (including
    an explicit ``None`` to set "unlimited", or ``0`` to "block") REPLACES the base
    value. Returns a new dict; inputs are not mutated.
    """
    result: dict = dict(base or {})
    for key, override_value in (override or {}).items():
        base_value = result.get(key)
        if isinstance(base_value, Mapping) and isinstance(override_value, Mapping):
            result[key] = merge_overrides(base_value, override_value)
        else:
            result[key] = override_value
    return result


__all__ = [
    "UNLIMITED",
    "BLOCKED",
    "METERED",
    "NOT_METERED",
    "resolve_entitlement",
    "is_unlimited",
    "is_blocked",
    "interpret_limit",
    "merge_overrides",
]
