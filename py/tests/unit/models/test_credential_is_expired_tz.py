"""Regression: Credential.is_expired must be timezone-safe.

Bug: `credential.expires_at` is a `DateTime(timezone=True)` column, so the DB
returns timezone-AWARE values. Comparing an aware datetime against naive
`datetime.now(timezone.utc).replace(tzinfo=None)` raises `TypeError: can't compare offset-naive and
offset-aware datetimes`. In the OAuth2 credential-test path that TypeError was
caught and surfaced as "Test failed: can't compare offset-naive and offset-aware
datetimes", so adding a Gmail (OAuth2) credential failed even after a successful
consent. These tests pin the tz-safe behavior.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.models.credential import OrganizationIntegrationCredential


def _cred(expires_at):
    # in-memory instance; the constructor accepts column kwargs, no session needed
    return OrganizationIntegrationCredential(expires_at=expires_at)


def test_aware_future_not_expired():
    exp = datetime.now(timezone.utc) + timedelta(hours=1)
    assert _cred(exp).is_expired is False  # must NOT raise


def test_aware_past_expired():
    exp = datetime.now(timezone.utc) - timedelta(hours=1)
    assert _cred(exp).is_expired is True


def test_naive_future_not_expired():
    # Defensive: a naive value (e.g. a legacy/naively-stored expiry) is coerced
    # to UTC rather than raising.
    exp = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
    assert _cred(exp).is_expired is False


def test_naive_past_expired():
    exp = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
    assert _cred(exp).is_expired is True


def test_none_never_expired():
    assert _cred(None).is_expired is False


def test_aware_comparison_does_not_raise():
    # The exact pre-fix failure: aware expires_at vs the comparison. Must be a
    # clean bool, never a TypeError.
    for delta in (timedelta(hours=1), timedelta(hours=-1), timedelta(0)):
        result = _cred(datetime.now(timezone.utc) + delta).is_expired
        assert isinstance(result, bool)
