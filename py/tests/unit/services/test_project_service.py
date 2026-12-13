"""Unit tests for the Projects control-plane helpers and the quota gate."""

from __future__ import annotations

import uuid

import pytest

from app.core.limit_errors import LimitExceeded
from app.services.projects.service import ProjectService, ProjectServiceError, _validate_label

pytestmark = pytest.mark.unit


# ----------------------------------------------------------------- labels


@pytest.mark.parametrize(
    "value",
    ["app", "my-project", "a1", "some-long-project-name", "x2"],
)
def test_validate_label_accepts_dns_safe_slugs(value):
    assert _validate_label(value, field="slug", max_length=64) == value


@pytest.mark.parametrize(
    "value",
    [
        "",           # empty
        "a",          # too short
        "1abc",       # leading digit
        "-abc",       # leading hyphen
        "abc-",       # trailing hyphen
        "a--b",       # doubled hyphen
        "has_under",  # underscore
        "has space",
        "has/slash",
        "x" * 65,     # too long
    ],
)
def test_validate_label_rejects_unsafe_slugs(value):
    with pytest.raises(ProjectServiceError) as exc:
        _validate_label(value, field="slug", max_length=64)
    assert exc.value.code == "invalid_slug"


def test_validate_label_normalizes_case_and_whitespace():
    assert _validate_label("  My-Project  ", field="slug", max_length=64) == "my-project"


# ------------------------------------------------------------------ quota


async def _resolve(bundle: dict):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("app.services.workspace_policy.workspace_policy", lambda: bundle)
        service = ProjectService(db=None)
        return await service._resolve_project_quota(uuid.uuid4())


async def test_quota_metered_returns_integer_cap():
    assert await _resolve({"quota": {"projects": 3}}) == 3


async def test_quota_null_means_unlimited():
    # null = UNLIMITED -> no cap to enforce.
    assert await _resolve({"quota": {"projects": None}}) is None


async def test_quota_absent_key_is_not_metered():
    # An absent key is NOT the same as null: the feature simply is not metered
    # for this plan, so the gate is a no-op rather than "unlimited by accident".
    assert await _resolve({"quota": {"seats": 5}}) is None


async def test_quota_zero_blocks_explicitly():
    # 0 = BLOCK, and must never be read as falsy-therefore-unlimited.
    with pytest.raises(LimitExceeded) as exc:
        await _resolve({"quota": {"projects": 0}})
    assert exc.value.envelope.code == "quota_exceeded"
    assert exc.value.envelope.key == "projects"
    assert exc.value.envelope.layer == "quota"
    assert exc.value.http_status == 403


async def test_projects_are_unlimited_unless_the_operator_sets_a_limit(monkeypatch):
    service = ProjectService(db=None)
    monkeypatch.delenv("MAX_PROJECTS", raising=False)
    assert await service._resolve_project_quota(uuid.uuid4()) is None
    monkeypatch.setenv("MAX_PROJECTS", "7")
    assert await service._resolve_project_quota(uuid.uuid4()) == 7
