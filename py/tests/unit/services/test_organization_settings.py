"""Unit tests for org.settings helpers backing model-visibility + composer-LLM.

These isolate the merge/reassign semantics of `update_organization_settings`
(SQLAlchemy doesn't track in-place JSONB mutation, so the column must be
reassigned) and the `get_composer_llm_default` fallback used by the composer
chat endpoint. The DB session is mocked — no Postgres needed.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.organization_service import OrganizationService


def _mock_session_with_org(org):
    """Return a fake AsyncSessionLocal() context manager whose execute() yields `org`."""
    exec_result = MagicMock()
    exec_result.scalar_one_or_none.return_value = org
    db = MagicMock()
    db.execute = AsyncMock(return_value=exec_result)
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm, db


@pytest.mark.asyncio
async def test_update_settings_merges_top_level_and_reassigns():
    org = MagicMock()
    org.settings = {"existing": 1, "llm_model_visibility": {"openai": [{"id": "gpt-5.5"}]}}
    cm, db = _mock_session_with_org(org)

    with patch("app.services.organization_service.AsyncSessionLocal", return_value=cm):
        result = await OrganizationService.update_organization_settings(
            "org-1", {"composer_llm": {"model_id": "x"}}
        )

    # New key added, untouched keys preserved.
    assert result["existing"] == 1
    assert result["composer_llm"] == {"model_id": "x"}
    assert result["llm_model_visibility"] == {"openai": [{"id": "gpt-5.5"}]}
    # Column REASSIGNED to a new dict (not mutated in place) so SQLAlchemy sees it.
    assert org.settings is result
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_settings_handles_none_settings_and_missing_org():
    org = MagicMock()
    org.settings = None  # never-set settings column
    cm, _ = _mock_session_with_org(org)
    with patch("app.services.organization_service.AsyncSessionLocal", return_value=cm):
        result = await OrganizationService.update_organization_settings(
            "org-1", {"llm_model_visibility": {"openrouter": [{"id": "openai/gpt-5.5"}]}}
        )
    assert result == {"llm_model_visibility": {"openrouter": [{"id": "openai/gpt-5.5"}]}}

    cm_missing, _ = _mock_session_with_org(None)  # org not found
    with patch("app.services.organization_service.AsyncSessionLocal", return_value=cm_missing):
        assert await OrganizationService.update_organization_settings("nope", {"a": 1}) is None


@pytest.mark.asyncio
async def test_get_composer_llm_default_stored_dict_wins_without_fallback():
    """A valid stored dict is returned verbatim and the catalog fallback is NOT consulted."""
    stored = {"model_id": "x", "provider_id": "openai", "integration_name": "openai"}
    resolver = MagicMock()
    resolver.get_default_composer_llm = MagicMock()
    with patch.object(
        OrganizationService,
        "get_organization_settings",
        new=AsyncMock(return_value={"composer_llm": stored}),
    ), patch(
        "app.services.model_resolution_service.get_model_resolution_service",
        return_value=resolver,
    ):
        assert await OrganizationService.get_composer_llm_default("org-1") == stored
    resolver.get_default_composer_llm.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("providers", [[], ["openai"], ["openai", "anthropic"]])
async def test_implicit_model_only_with_one_configured_provider(providers):
    import uuid
    session = MagicMock()
    session.scalars = AsyncMock()
    result = MagicMock()
    result.all.return_value = providers
    session.scalars.return_value = result
    with patch.object(OrganizationService, "get_organization_settings", new=AsyncMock(return_value={})), \
         patch("app.services.organization_service.AsyncSessionLocal") as factory:
        factory.return_value.__aenter__.return_value = session
        selected = await OrganizationService.get_composer_llm_default(str(uuid.uuid4()))
    if len(providers) == 1:
        assert selected["integration_name"] == providers[0]
    else:
        assert selected is None
