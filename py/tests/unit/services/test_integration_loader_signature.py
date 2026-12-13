"""Signature guards for IntegrationLoader.list_integrations.

Cheap, DB-free regression test for the N+1 fix on /integrations/browse:
the endpoint relies on `include_details=True` to pull actions/models/auth_schemas
in a single SELECT instead of looping with get_integration. If the parameter
disappears or flips its default, the browse endpoint silently regresses to N+1.
"""
import inspect

from app.services.integration_loader import IntegrationLoader


def test_list_integrations_accepts_include_details():
    sig = inspect.signature(IntegrationLoader.list_integrations)
    assert "include_details" in sig.parameters, (
        "list_integrations must expose include_details so /integrations/browse "
        "can avoid the per-item get_integration loop."
    )


def test_list_integrations_include_details_defaults_false():
    sig = inspect.signature(IntegrationLoader.list_integrations)
    param = sig.parameters["include_details"]
    assert param.default is False, (
        "Default must stay False to preserve lightweight responses for "
        "existing callers like /tools, /llm-providers, /knowledge-providers."
    )
