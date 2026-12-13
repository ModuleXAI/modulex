"""Phase 0 Task 4 — entitlements reader/override helper (items 33/58).

Proves the three value states are distinguished: null=unlimited, 0=block,
absent=not-metered.
"""
from app.core.entitlements import (
    BLOCKED,
    METERED,
    NOT_METERED,
    UNLIMITED,
    interpret_limit,
    is_blocked,
    is_unlimited,
    merge_overrides,
    resolve_entitlement,
)


# ---- resolve_entitlement ----------------------------------------------------


def test_absent_key_returns_default():
    assert resolve_entitlement({}, "max_knowledge_bases") is None
    assert resolve_entitlement({}, "max_knowledge_bases", default=7) == 7
    assert resolve_entitlement(None, "x", default="d") == "d"


def test_present_null_and_zero_are_preserved():
    ent = {"quota": {"seats": None, "projects": 0, "knowledge_bases": 10}}
    assert resolve_entitlement(ent, "quota.seats") is None  # unlimited preserved
    assert resolve_entitlement(ent, "quota.projects") == 0  # block preserved
    assert resolve_entitlement(ent, "quota.knowledge_bases") == 10


def test_dotted_path_missing_segment_returns_default():
    ent = {"quota": {"seats": 5}}
    assert resolve_entitlement(ent, "quota.nope", default=-1) == -1
    assert resolve_entitlement(ent, "missing.deep", default=-1) == -1


# ---- semantics predicates ---------------------------------------------------


def test_is_unlimited():
    assert is_unlimited(None) is True
    assert is_unlimited(0) is False
    assert is_unlimited(10) is False


def test_is_blocked_only_numeric_zero():
    assert is_blocked(0) is True
    assert is_blocked(0.0) is True
    assert is_blocked(None) is False
    assert is_blocked(5) is False
    # a feature flag False is NOT a numeric block
    assert is_blocked(False) is False


def test_interpret_limit_four_states():
    ent = {"quota": {"seats": None, "projects": 0, "kb": 10}}
    assert interpret_limit(ent, "quota.seats") == UNLIMITED
    assert interpret_limit(ent, "quota.projects") == BLOCKED
    assert interpret_limit(ent, "quota.kb") == METERED
    assert interpret_limit(ent, "quota.absent") == NOT_METERED


# ---- merge_overrides --------------------------------------------------------


def test_merge_overrides_deep_and_replace():
    base = {"rate_limit": {"sync_exec": 50, "api": 30}, "feature": {"teammates": False}}
    override = {"rate_limit": {"sync_exec": None}, "feature": {"teammates": True}}
    merged = merge_overrides(base, override)
    # override wins per-key; nested dicts merge
    assert merged["rate_limit"]["sync_exec"] is None  # unlimited override
    assert merged["rate_limit"]["api"] == 30  # base preserved
    assert merged["feature"]["teammates"] is True
    # inputs not mutated
    assert base["rate_limit"]["sync_exec"] == 50


def test_merge_overrides_handles_none_inputs():
    assert merge_overrides(None, None) == {}
    assert merge_overrides({"a": 1}, None) == {"a": 1}
    assert merge_overrides(None, {"a": 1}) == {"a": 1}
