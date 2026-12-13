"""Unit tests for composer production HITL tools (Phase 1).

These tests verify argument-shape contracts without standing up a
LangGraph. `interrupt()` is monkey-patched per-test so the tool returns
the captured payload + mocked resume value instead of pausing.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.services.composer import composer_hitl_tools
from app.services.composer.composer_hitl_tools import (
    ask_user_choice,
    ask_user_free_text,
    ask_user_multi_choice,
    ask_user_yes_no,
    request_credential,
)


def _mock_interrupt(captured: dict, resume_value: dict):
    """Return a stand-in for `interrupt()` that records the payload."""
    def _inner(payload):
        captured["payload"] = payload
        return resume_value
    return _inner


# ────────────────────────── ask_user_choice ──────────────────────────


@pytest.mark.asyncio
async def test_ask_user_choice_builds_correct_envelope():
    """Happy path: tool builds SingleChoiceRequest, request_id has
    `choice-` prefix, options pass through with semantic labels."""
    captured: dict = {}
    resume_value = {
        "kind": "single_choice",
        "selected_value": "anthropic",
    }
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, resume_value),
    ):
        result = await ask_user_choice(
            question="Which LLM provider?",
            options=[
                {"value": "anthropic", "label": "Anthropic Claude"},
                {"value": "openai", "label": "OpenAI GPT-4"},
            ],
        )

    assert result == {"received": resume_value}
    payload = captured["payload"]
    assert payload["type"] == "user_input_request"
    data = payload["data"]
    assert data["kind"] == "single_choice"
    assert data["request_id"].startswith("choice-")
    assert len(data["request_id"]) == len("choice-") + 12
    assert data["message"] == "Which LLM provider?"
    assert data["allow_free_text"] is False
    # Phase 1f: all 4 basic ask_user_* tools default required=False so
    # the FE renders an inline Skip button on every popup.
    assert data["required"] is False
    assert data["context"] is None
    assert len(data["options"]) == 2
    assert data["options"][0]["value"] == "anthropic"
    assert data["options"][0]["label"] == "Anthropic Claude"


@pytest.mark.asyncio
async def test_ask_user_choice_passes_through_optional_fields():
    """allow_free_text, required, context, and option metadata all
    survive the envelope build."""
    captured: dict = {}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, {"kind": "skipped"}),
    ):
        await ask_user_choice(
            question="Pick a provider",
            options=[
                {
                    "value": "a",
                    "label": "Anthropic",
                    "description": "Claude family",
                    "icon": "anthropic",
                    "badge": "recommended",
                },
                {"value": "o", "label": "OpenAI"},
            ],
            allow_free_text=True,
            context={"icon": "llm"},
        )

    data = captured["payload"]["data"]
    assert data["allow_free_text"] is True
    # Phase 1g: tool envelope always emits required=False — no
    # caller-side knob remains.
    assert data["required"] is False
    assert data["context"] == {"icon": "llm"}
    opt = data["options"][0]
    assert opt["description"] == "Claude family"
    assert opt["icon"] == "anthropic"
    assert opt["badge"] == "recommended"


@pytest.mark.asyncio
async def test_ask_user_choice_rejects_empty_options():
    """`SingleChoiceRequest.options` has min_length=1."""
    with pytest.raises(ValidationError):
        await ask_user_choice(question="Pick one", options=[])


@pytest.mark.asyncio
async def test_ask_user_choice_rejects_too_many_options():
    """`SingleChoiceRequest.options` has max_length=10."""
    options = [
        {"value": f"v{i}", "label": f"Label {i}"} for i in range(11)
    ]
    with pytest.raises(ValidationError):
        await ask_user_choice(question="Pick one", options=options)


@pytest.mark.asyncio
async def test_ask_user_choice_rejects_option_missing_label():
    """`ChoiceOption.label` is required."""
    with pytest.raises(ValidationError):
        await ask_user_choice(
            question="Pick one",
            options=[{"value": "a"}],  # missing 'label'
        )


# ────────────────────────── ask_user_yes_no ──────────────────────────


@pytest.mark.asyncio
async def test_ask_user_yes_no_builds_correct_envelope():
    """Happy path: tool builds YesNoRequest, request_id has `yesno-`
    prefix, default labels are English ("Yes" / "No")."""
    captured: dict = {}
    resume_value = {"kind": "yes_no", "answer": True}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, resume_value),
    ):
        result = await ask_user_yes_no(question="Proceed?")

    assert result == {"received": resume_value}
    data = captured["payload"]["data"]
    assert data["kind"] == "yes_no"
    assert data["request_id"].startswith("yesno-")
    assert len(data["request_id"]) == len("yesno-") + 12
    assert data["message"] == "Proceed?"
    assert data["yes_label"] == "Yes"
    assert data["no_label"] == "No"
    # Phase 1f: default required=False — Skip everywhere.
    assert data["required"] is False


@pytest.mark.asyncio
async def test_ask_user_yes_no_label_overrides():
    """LLM can override yes/no labels for sharper phrasing."""
    captured: dict = {}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, {"kind": "yes_no", "answer": False}),
    ):
        await ask_user_yes_no(
            question="Delete this node?",
            yes_label="Yes, delete",
            no_label="Cancel",
            context={"icon": "warning"},
        )

    data = captured["payload"]["data"]
    assert data["yes_label"] == "Yes, delete"
    assert data["no_label"] == "Cancel"
    # Phase 1g: envelope always emits required=False (no caller knob).
    assert data["required"] is False
    assert data["context"] == {"icon": "warning"}


# ────────────────────────── ask_user_free_text ──────────────────────────


@pytest.mark.asyncio
async def test_ask_user_free_text_builds_correct_envelope():
    """Happy path: tool builds FreeTextRequest, request_id has
    `text-` prefix, single-line defaults flow through."""
    captured: dict = {}
    resume_value = {"kind": "free_text", "text": "my-workflow"}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, resume_value),
    ):
        result = await ask_user_free_text(
            question="Name your workflow",
        )

    assert result == {"received": resume_value}
    data = captured["payload"]["data"]
    assert data["kind"] == "free_text"
    assert data["request_id"].startswith("text-")
    assert len(data["request_id"]) == len("text-") + 12
    assert data["message"] == "Name your workflow"
    assert data["placeholder"] is None
    assert data["multiline"] is False
    assert data["min_length"] == 0
    assert data["max_length"] is None


@pytest.mark.asyncio
async def test_ask_user_free_text_multiline_with_bounds():
    """Multiline + length bounds + placeholder all survive."""
    captured: dict = {}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(
            captured, {"kind": "free_text", "text": "Long answer"}
        ),
    ):
        await ask_user_free_text(
            question="Describe the goal",
            placeholder="e.g., research climate policy",
            multiline=True,
            min_length=10,
            max_length=500,
            context={"hint": "be specific"},
        )

    data = captured["payload"]["data"]
    assert data["placeholder"] == "e.g., research climate policy"
    assert data["multiline"] is True
    assert data["min_length"] == 10
    assert data["max_length"] == 500
    assert data["required"] is False
    assert data["context"] == {"hint": "be specific"}


# ────────────────────────── ask_user_multi_choice ──────────────────────────


@pytest.mark.asyncio
async def test_ask_user_multi_choice_builds_correct_envelope():
    """Happy path: tool builds MultiChoiceRequest, request_id has
    `multi-` prefix, min/max defaults flow through."""
    captured: dict = {}
    resume_value = {
        "kind": "multi_choice",
        "selected_values": ["a", "c"],
    }
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, resume_value),
    ):
        result = await ask_user_multi_choice(
            question="Pick features to enable",
            options=[
                {"value": "a", "label": "Auto-retry"},
                {"value": "b", "label": "Logging"},
                {"value": "c", "label": "Caching"},
            ],
        )

    assert result == {"received": resume_value}
    data = captured["payload"]["data"]
    assert data["kind"] == "multi_choice"
    assert data["request_id"].startswith("multi-")
    assert len(data["request_id"]) == len("multi-") + 12
    assert data["message"] == "Pick features to enable"
    assert len(data["options"]) == 3
    assert data["min_selections"] == 0
    assert data["max_selections"] is None


@pytest.mark.asyncio
async def test_ask_user_multi_choice_bounded_selections():
    """min_selections / max_selections + required + context all
    survive the envelope build."""
    captured: dict = {}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(
            captured,
            {"kind": "multi_choice", "selected_values": ["a"]},
        ),
    ):
        await ask_user_multi_choice(
            question="Pick 1-2 integrations",
            options=[
                {"value": "slack", "label": "Slack"},
                {"value": "discord", "label": "Discord"},
                {"value": "email", "label": "Email"},
            ],
            min_selections=1,
            max_selections=2,
            context={"icon": "integrations"},
        )

    data = captured["payload"]["data"]
    assert data["min_selections"] == 1
    assert data["max_selections"] == 2
    assert data["required"] is False
    assert data["context"] == {"icon": "integrations"}


@pytest.mark.asyncio
async def test_ask_user_multi_choice_rejects_empty_options():
    """`MultiChoiceRequest.options` has min_length=1."""
    with pytest.raises(ValidationError):
        await ask_user_multi_choice(question="Pick some", options=[])


@pytest.mark.asyncio
async def test_ask_user_multi_choice_rejects_too_many_options():
    """`MultiChoiceRequest.options` has max_length=20."""
    options = [
        {"value": f"v{i}", "label": f"Label {i}"} for i in range(21)
    ]
    with pytest.raises(ValidationError):
        await ask_user_multi_choice(
            question="Pick some", options=options,
        )


# ────────────────────────── request_credential ──────────────────────────


@pytest.mark.asyncio
async def test_request_credential_oauth2_happy_path():
    """OAuth2 auth_option with endpoint → envelope builds, request_id
    has `cred-` prefix, kind is `credential_request`."""
    captured: dict = {}
    resume_value = {
        "kind": "credential_added",
        "credential_id": "abc-123",
        "integration_name": "slack",
        "auth_type": "oauth2",
    }
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, resume_value),
    ):
        result = await request_credential(
            integration_name="slack",
            integration_display_name="Slack",
            auth_options=[
                {
                    "auth_type": "oauth2",
                    "display_name": "Connect via Slack OAuth",
                    "oauth_initiate_endpoint": (
                        "https://api.modulex.example/credentials/oauth2/"
                        "initiate?integration=slack"
                    ),
                    "test_supported": True,
                },
            ],
            integration_logo="https://cdn.modulex.example/logos/slack.svg",
            pending_node_name="Send Slack Message",
        )

    assert result == {"received": resume_value}
    data = captured["payload"]["data"]
    assert data["kind"] == "credential_request"
    assert data["request_id"].startswith("cred-")
    assert len(data["request_id"]) == len("cred-") + 12
    assert data["integration_name"] == "slack"
    assert data["integration_display_name"] == "Slack"
    assert data["integration_logo"] == (
        "https://cdn.modulex.example/logos/slack.svg"
    )
    assert data["pending_node_name"] == "Send Slack Message"
    assert len(data["auth_options"]) == 1
    opt = data["auth_options"][0]
    assert opt["auth_type"] == "oauth2"
    assert opt["oauth_initiate_endpoint"].startswith("https://")
    assert opt["test_supported"] is True


@pytest.mark.asyncio
async def test_request_credential_form_based_auth_passes_through():
    """api_key auth_option with fields list survives the wire."""
    captured: dict = {}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(
            captured,
            {
                "kind": "credential_added",
                "credential_id": "xyz",
                "integration_name": "openai",
                "auth_type": "api_key",
            },
        ),
    ):
        await request_credential(
            integration_name="openai",
            integration_display_name="OpenAI",
            auth_options=[
                {
                    "auth_type": "api_key",
                    "display_name": "API Key",
                    "fields": [
                        {
                            "name": "api_key",
                            "type": "password",
                            "required": True,
                            "label": "Secret key",
                            "placeholder": "sk-...",
                        }
                    ],
                    "setup_instructions": [
                        "Open https://platform.openai.com/api-keys",
                        "Click 'Create new secret key'",
                    ],
                    "test_supported": True,
                },
            ],
        )

    opt = captured["payload"]["data"]["auth_options"][0]
    assert opt["auth_type"] == "api_key"
    assert opt["fields"][0]["name"] == "api_key"
    assert opt["fields"][0]["type"] == "password"
    assert len(opt["setup_instructions"]) == 2


@pytest.mark.asyncio
async def test_request_credential_oauth2_without_endpoint_raises():
    """LLM-correctable error: oauth2 auth_option needs the initiate
    URL or the FE has nowhere to open the popup."""
    with pytest.raises(ValueError, match="oauth_initiate_endpoint"):
        await request_credential(
            integration_name="slack",
            integration_display_name="Slack",
            auth_options=[
                {
                    "auth_type": "oauth2",
                    "display_name": "Connect Slack",
                    # oauth_initiate_endpoint missing
                },
            ],
        )


@pytest.mark.asyncio
async def test_request_credential_rejects_empty_auth_options():
    """`CredentialRequest.auth_options` has min_length=1."""
    with pytest.raises(ValidationError):
        await request_credential(
            integration_name="slack",
            integration_display_name="Slack",
            auth_options=[],
        )


@pytest.mark.asyncio
async def test_request_credential_rejects_unknown_auth_type():
    """`CredentialAuthOption.auth_type` is a Literal — unknown values
    fail at Pydantic validation."""
    with pytest.raises(ValidationError):
        await request_credential(
            integration_name="slack",
            integration_display_name="Slack",
            auth_options=[
                {
                    "auth_type": "totally_made_up",
                    "display_name": "Nope",
                },
            ],
        )


@pytest.mark.asyncio
async def test_request_credential_optional_fields_default_correctly():
    """When optional kwargs are omitted, the envelope carries
    sensible defaults: no logo / pending_node_name / context, and
    `required=False` (Phase 1c smoke fix — credentials should
    default to deferrable so the FE renders an inline "Skip for
    now" button; without it, skipping requires a 3-click recovery
    via popup_closed → ask_user_choice)."""
    captured: dict = {}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, {"kind": "skipped"}),
    ):
        await request_credential(
            integration_name="openai",
            integration_display_name="OpenAI",
            auth_options=[
                {
                    "auth_type": "api_key",
                    "display_name": "API Key",
                },
            ],
        )

    data = captured["payload"]["data"]
    assert data["integration_logo"] is None
    assert data["pending_node_name"] is None
    assert data["required"] is False
    assert data["context"] is None


@pytest.mark.asyncio
async def test_request_credential_required_true_when_override():
    """Caller can still force `required=True` for workflows that
    genuinely cannot proceed without the credential. FE then hides
    the Skip button."""
    captured: dict = {}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(
            captured,
            {
                "kind": "credential_added",
                "credential_id": "x",
                "integration_name": "openai",
                "auth_type": "api_key",
            },
        ),
    ):
        await request_credential(
            integration_name="openai",
            integration_display_name="OpenAI",
            auth_options=[
                {"auth_type": "api_key", "display_name": "API Key"},
            ],
            required=True,
        )

    assert captured["payload"]["data"]["required"] is True


@pytest.mark.asyncio
async def test_request_credential_returns_skipped_response_when_user_skips():
    """When the FE delivers SkippedResponse (user clicked Skip),
    the tool surfaces it verbatim to the agent — same as the
    other ask_user_* tools handle their skipped path."""
    captured: dict = {}
    skipped = {"kind": "skipped", "reason": None}
    with patch.object(
        composer_hitl_tools, "interrupt",
        _mock_interrupt(captured, skipped),
    ):
        result = await request_credential(
            integration_name="slack",
            integration_display_name="Slack",
            auth_options=[
                {
                    "auth_type": "oauth2",
                    "display_name": "Connect Slack",
                    "oauth_initiate_endpoint": (
                        "https://api.modulex.example/credentials/oauth2/initiate"
                    ),
                },
            ],
        )

    assert result == {"received": skipped}
    # Default required=False is what enabled the FE to show Skip in
    # the first place — guard the wire contract.
    assert captured["payload"]["data"]["required"] is False
