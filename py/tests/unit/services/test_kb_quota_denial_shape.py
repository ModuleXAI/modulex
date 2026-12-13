"""KB storage-quota denials must be the SAME structured envelope the Files product emits (2e).

Before this, a knowledge quota breach returned a plain {"detail": ...} 403 with no numbers, while
the Files side returned a structured DenialEnvelope. The frontend routes all 403s through its
denial channel, so the inconsistency meant KB breaches could not render an upgrade CTA.
"""
from __future__ import annotations

import pytest

from app.core.limit_errors import LimitExceeded
from app.api.knowledge import _raise_kb_quota_denied
from app.services.knowledge.knowledge_base_service import KnowledgeBaseQuotaExceededError


def test_error_carries_key_limit_and_current():
    err = KnowledgeBaseQuotaExceededError(
        "over", quota_key="storage_bytes", limit=1000, current=900
    )
    assert (err.quota_key, err.limit, err.current) == ("storage_bytes", 1000, 900)


def test_defaults_are_safe_when_untagged():
    err = KnowledgeBaseQuotaExceededError("over")
    assert err.quota_key == "storage" and err.limit is None and err.current is None


def test_maps_to_structured_denial_envelope():
    err = KnowledgeBaseQuotaExceededError(
        "over", quota_key="storage_bytes", limit=1000, current=900
    )
    with pytest.raises(LimitExceeded) as excinfo:
        _raise_kb_quota_denied(err)
    denial = excinfo.value
    assert denial.http_status == 403
    envelope = denial.envelope
    # The structured envelope must carry the quota layer + the real numbers (not just a message).
    assert envelope.layer == "quota"
    assert envelope.key == "storage_bytes"
    assert envelope.limit == 1000
    assert envelope.current == 900


def test_per_file_and_docs_breaches_carry_their_own_keys():
    """Different quota classes must not all report as 'storage_bytes'."""
    for key in ("max_file_size_bytes", "docs_per_kb"):
        err = KnowledgeBaseQuotaExceededError("x", quota_key=key, limit=5, current=6)
        with pytest.raises(LimitExceeded) as excinfo:
            _raise_kb_quota_denied(err)
        assert excinfo.value.envelope.key == key
