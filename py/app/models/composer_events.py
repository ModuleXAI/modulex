"""Composer interrupt event schemas (Phase 0 wire contract).

Discriminated unions for UserInputRequest and UserInputResponse.
The wire contract between composer backend and UI when the agent
pauses via LangGraph interrupt() to ask the user a structured question.

Master plan: MODULEX_COMPOSER_INTERRUPT_PLAN.md §4.
Phase 5c verdict: unchanged (briefing §11.5.20) — Pydantic v2.5+ discriminated
union API is stable; no upstream feature replaces this application-level
wire contract.
"""
from __future__ import annotations

from typing import Annotated, List, Literal, Optional, Union

from pydantic import BaseModel, Field, TypeAdapter


# ──────────────────────────── Common envelope ────────────────────────────
class UserInputRequestBase(BaseModel):
    request_id: str = Field(..., description="Unique id for this question instance")
    message: str = Field(..., description="Markdown-supported prompt shown to user")
    required: bool = Field(default=True, description="Whether user can skip")
    allow_free_text: bool = Field(
        default=False, description="Escape hatch: 'write your own' option"
    )
    context: Optional[dict] = Field(default=None)
    timeout_hint_seconds: Optional[int] = Field(default=None)


# ──────────────────────────── ChoiceOption ────────────────────────────
class ChoiceOption(BaseModel):
    value: str
    label: str
    description: Optional[str] = None
    icon: Optional[str] = None
    badge: Optional[str] = None


# ──────────────────────────── Question kinds ────────────────────────────
class SingleChoiceRequest(UserInputRequestBase):
    kind: Literal["single_choice"] = "single_choice"
    options: List[ChoiceOption] = Field(..., min_length=1, max_length=10)


class MultiChoiceRequest(UserInputRequestBase):
    kind: Literal["multi_choice"] = "multi_choice"
    options: List[ChoiceOption] = Field(..., min_length=1, max_length=20)
    min_selections: int = 0
    max_selections: Optional[int] = None


class YesNoRequest(UserInputRequestBase):
    kind: Literal["yes_no"] = "yes_no"
    yes_label: str = "Yes"
    no_label: str = "No"


class FreeTextRequest(UserInputRequestBase):
    kind: Literal["free_text"] = "free_text"
    placeholder: Optional[str] = None
    multiline: bool = False
    min_length: int = 0
    max_length: Optional[int] = None


# ──────────────────────────── Credential request ────────────────────────────
class CredentialAuthOption(BaseModel):
    auth_type: Literal[
        "oauth2", "api_key", "bearer_token", "custom"
    ]
    display_name: str
    fields: Optional[List[dict]] = None
    oauth_initiate_endpoint: Optional[str] = None
    setup_instructions: Optional[List[str]] = None
    test_supported: bool = False


class CredentialRequest(UserInputRequestBase):
    kind: Literal["credential_request"] = "credential_request"
    integration_name: str
    integration_display_name: str
    integration_logo: Optional[str] = None
    auth_options: List[CredentialAuthOption] = Field(..., min_length=1)
    pending_node_name: Optional[str] = None


# ──────────────────────────── Discriminated union ────────────────────────────
UserInputRequest = Annotated[
    Union[
        SingleChoiceRequest,
        MultiChoiceRequest,
        YesNoRequest,
        FreeTextRequest,
        CredentialRequest,
    ],
    Field(discriminator="kind"),
]

_request_adapter: TypeAdapter[UserInputRequest] = TypeAdapter(UserInputRequest)


def parse_user_input_request(payload: dict) -> UserInputRequest:
    """Parse a raw dict into the correct UserInputRequest subtype.

    Raises pydantic.ValidationError if 'kind' is unknown or payload invalid.
    """
    return _request_adapter.validate_python(payload)


# ──────────────────────────── Response kinds ────────────────────────────
class SingleChoiceResponse(BaseModel):
    kind: Literal["single_choice"] = "single_choice"
    selected_value: Optional[str] = None
    free_text: Optional[str] = None


class MultiChoiceResponse(BaseModel):
    kind: Literal["multi_choice"] = "multi_choice"
    selected_values: List[str]


class YesNoResponse(BaseModel):
    kind: Literal["yes_no"] = "yes_no"
    answer: bool


class FreeTextResponse(BaseModel):
    kind: Literal["free_text"] = "free_text"
    text: str


class CredentialAddedResponse(BaseModel):
    kind: Literal["credential_added"] = "credential_added"
    credential_id: str
    integration_name: str
    auth_type: str


class CredentialFailedResponse(BaseModel):
    kind: Literal["credential_failed"] = "credential_failed"
    integration_name: str
    auth_type: str
    error_code: Literal[
        "oauth_denied",
        "oauth_provider_error",
        "invalid_credentials",
        "network_error",
        "popup_closed",
        "timeout",
        "unknown",
    ]
    error_message: str
    retryable: bool = True
    provider_details: Optional[dict] = None


class SkippedResponse(BaseModel):
    kind: Literal["skipped"] = "skipped"
    reason: Optional[str] = None


UserInputResponse = Annotated[
    Union[
        SingleChoiceResponse,
        MultiChoiceResponse,
        YesNoResponse,
        FreeTextResponse,
        CredentialAddedResponse,
        CredentialFailedResponse,
        SkippedResponse,
    ],
    Field(discriminator="kind"),
]

_response_adapter: TypeAdapter[UserInputResponse] = TypeAdapter(UserInputResponse)


def parse_user_input_response(payload: dict) -> UserInputResponse:
    return _response_adapter.validate_python(payload)


# ──────────────────────────── SSE wire envelope ────────────────────────────
class ComposerUserInputRequestEvent(BaseModel):
    """Top-level SSE event published via redis_service.publish_event(run_id, ...).

    Channel resolved by redis_event_service._get_channel_name(run_id) to
    workflow:run:{run_id}:events (see briefing §2.8).
    """
    type: Literal["user_input_request"] = "user_input_request"
    data: UserInputRequest


# ──────────────────────────── Resume endpoint payload ────────────────────────────
class ComposerResumeRequest(BaseModel):
    """Body of POST /composer/chat/{chat_id}/resume.

    The `llm` field is required because the executor needs to rebuild the
    chat_model on resume (LangGraph checkpoint persists graph state, not the
    in-process model instance). The frontend already holds the llm config
    from the original `/chat` call and round-trips it here. Phase 0 plan §11
    locked decision: resume body carries minimal authentication+answer data;
    llm config is part of "what the run needs to execute", not what
    identifies the answer. Loose-typed as Dict so we don't pull
    workflow_schemas.LLMConfigModel into the wire-schema module; consumer
    validates via LLMConfigModel(**body.llm) at the executor layer.

    Expected llm dict keys (mirrors POST /chat body):
      - integration_name (required)
      - provider_id (required)
      - model_id (required)
      - credential_id (optional)
    """
    request_id: str
    response: UserInputResponse
    llm: Optional[dict] = Field(
        default=None,
        description=(
            "LLM provider config for rebuilding the chat_model on resume. "
            "Required for production resume; optional in test fixtures that "
            "inject the agent directly."
        ),
    )
